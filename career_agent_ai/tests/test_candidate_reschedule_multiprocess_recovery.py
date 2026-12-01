"""Separate-process crash recovery for candidate-approved rescheduling."""

from __future__ import annotations

import json
import multiprocessing
import os
import queue
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from wsgiref.simple_server import WSGIRequestHandler, make_server

import pytest

from career_agent_ai.application.api import CandidateScheduleActionWSGIApp
from career_agent_ai.application.storage.sqlite_candidate_schedule_execution_lease import (
    SQLiteCandidateScheduleExecutionLeaseRepository,
    candidate_schedule_execution_lease_database_path,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_external_action_repository import (
    SQLiteExternalActionOperationRepository,
)
from career_agent_ai.application.storage.sqlite_sandbox_calendar_provider import (
    SQLiteSandboxCalendarProvider,
    SandboxCalendarOutcome,
)
from career_agent_ai.application.storage.sqlite_scheduling_repository import (
    SQLiteSchedulingRepository,
)
from career_agent_ai.tests.test_candidate_schedule_actions import (
    END,
    EVENT_ID,
    OWNER,
    START,
    ZONE,
    _body,
    _event,
    _seed,
)


class QuietHandler(WSGIRequestHandler):
    """Suppress request logs from loopback-only process-isolation servers."""

    def log_message(self, format, *args):
        pass


def _serve_candidate_process(
    database_path,
    role,
    ready_queue,
    stop_event,
    provider_entered,
    release_provider,
    second_plan_called,
    first_plan_calls,
):
    """Host an independent WSGI app and SQLite/provider stack in one OS process."""
    if role == "crash":
        import career_agent_ai.application.api.candidate_schedule_actions as api_module

        original_provider = api_module.SQLiteSandboxCalendarProvider

        class ExitAfterCommittedReschedule(original_provider):
            def _deliver(
                self,
                action,
                operation_id,
                delivered,
                **kwargs,
            ):
                result = super()._deliver(
                    action,
                    operation_id,
                    delivered,
                    **kwargs,
                )
                if action == "reschedule":
                    os._exit(73)
                return result

        api_module.SQLiteSandboxCalendarProvider = ExitAfterCommittedReschedule

    def outcome_plan(operation_id, attempt_no):
        if role == "crash":
            with first_plan_calls.get_lock():
                first_plan_calls.value += 1
            provider_entered.set()
            if not release_provider.wait(timeout=30):
                raise TimeoutError("The test did not release the first provider process.")
            return SandboxCalendarOutcome.SUCCESS

        second_plan_called.set()
        raise AssertionError("Recovery must never execute a second calendar provider attempt.")

    def resolve_bearer(token):
        return OWNER if token == "owner-token" else None

    server = None
    serving_thread = None
    try:
        app = CandidateScheduleActionWSGIApp(
            database_path=database_path,
            resolve_bearer=resolve_bearer,
            outcome_plan=outcome_plan,
        )
        server = make_server(
            "127.0.0.1",
            0,
            app,
            handler_class=QuietHandler,
        )
        from threading import Thread

        serving_thread = Thread(target=server.serve_forever, daemon=True)
        serving_thread.start()
        ready_queue.put(("ready", server.server_port))
        stop_event.wait(timeout=90)
    except BaseException as exc:
        try:
            ready_queue.put(("error", repr(exc)))
        except Exception:
            pass
        raise
    finally:
        if server is not None:
            if serving_thread is not None and serving_thread.is_alive():
                server.shutdown()
                serving_thread.join(timeout=10)
            server.server_close()


def _start_process(ctx, database_path, role, shared):
    ready_queue = ctx.Queue()
    stop_event = ctx.Event()
    process = ctx.Process(
        target=_serve_candidate_process,
        args=(str(database_path), role, ready_queue, stop_event, *shared),
    )
    process.start()
    try:
        state, value = ready_queue.get(timeout=20)
    except queue.Empty as exc:
        if process.is_alive():
            process.terminate()
            process.join(timeout=10)
        ready_queue.close()
        ready_queue.join_thread()
        raise AssertionError("Candidate WSGI process did not become ready.") from exc
    if state != "ready":
        process.join(timeout=1)
        if process.is_alive():
            process.terminate()
            process.join(timeout=10)
        ready_queue.close()
        ready_queue.join_thread()
        raise AssertionError("Candidate WSGI process failed to start: " + str(value))
    return process, stop_event, ready_queue, "http://127.0.0.1:" + str(value)


def _stop_process(process, stop_event):
    if process is None:
        return
    if process.is_alive():
        stop_event.set()
        process.join(timeout=10)
    if process.is_alive():
        process.terminate()
        process.join(timeout=10)
    assert not process.is_alive()


def _request(url, *, method, body=None):
    headers = {"Authorization": "Bearer owner-token"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body, separators=(",", ":")).encode("utf-8")
    request = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(request, timeout=20) as response:
            return response.status, json.loads(response.read())
    except HTTPError as error:
        return error.code, json.loads(error.read())


def _snapshot(path, operation_id):
    connection = sqlite3.connect(path)
    try:
        event = connection.execute(
            """
            SELECT status, version, active_action_operation_id
            FROM scheduling_events
            WHERE event_id = ?
            """,
            (EVENT_ID,),
        ).fetchone()
        operation = connection.execute(
            """
            SELECT status
            FROM external_action_operations
            WHERE operation_id = ?
            """,
            (operation_id,),
        ).fetchone()
        intents = connection.execute(
            """
            SELECT COUNT(*)
            FROM sandbox_calendar_intents
            WHERE operation_id = ?
            """,
            (operation_id,),
        ).fetchone()[0]
        attempts = connection.execute(
            """
            SELECT attempt_no, outcome
            FROM sandbox_calendar_attempts
            WHERE operation_id = ?
            ORDER BY attempt_no
            """,
            (operation_id,),
        ).fetchall()
        effect = connection.execute(
            """
            SELECT action, replays
            FROM sandbox_calendar_effects
            WHERE operation_id = ?
            """,
            (operation_id,),
        ).fetchone()
        return event, operation, intents, attempts, effect
    finally:
        connection.close()


def test_candidate_reschedule_crash_after_provider_commit_recovers_across_processes(
    tmp_path,
):
    """A second process reconciles a committed effect after the first process exits."""
    path = tmp_path / "candidate-reschedule-process-crash.sqlite"
    _seed(path, _event())

    # Pre-create the main and lease schemas so the duplicate request is read-only
    # while the first process holds the sandbox provider's writer transaction.
    database = SQLiteDatabase(str(path))
    try:
        SQLiteSchedulingRepository(database)
        SQLiteExternalActionOperationRepository(database)
        SQLiteSandboxCalendarProvider(database)
    finally:
        database.close()

    lease_path = candidate_schedule_execution_lease_database_path(str(path))
    lease_database = SQLiteDatabase(lease_path)
    try:
        SQLiteCandidateScheduleExecutionLeaseRepository(lease_database)
    finally:
        lease_database.close()

    from datetime import datetime, timezone

    target_start = datetime.fromisoformat(START).astimezone(timezone.utc)
    target_end = datetime.fromisoformat(END).astimezone(timezone.utc)
    operation_id = CandidateScheduleActionWSGIApp._operation_id(
        OWNER, EVENT_ID, 1, target_start, target_end, ZONE
    )

    ctx = multiprocessing.get_context("spawn")
    provider_entered = ctx.Event()
    release_provider = ctx.Event()
    second_plan_called = ctx.Event()
    first_plan_calls = ctx.Value("i", 0)
    shared = (
        provider_entered,
        release_provider,
        second_plan_called,
        first_plan_calls,
    )

    first_process = second_process = None
    first_stop = second_stop = None
    first_ready = second_ready = None
    try:
        first_process, first_stop, first_ready, first_url = _start_process(
            ctx, path, "crash", shared
        )
        second_process, second_stop, second_ready, second_url = _start_process(
            ctx, path, "recovery", shared
        )

        with ThreadPoolExecutor(max_workers=1) as executor:
            first_future = executor.submit(
                _request,
                first_url + CandidateScheduleActionWSGIApp.RESCHEDULE_PATH,
                method="POST",
                body=_body(),
            )
            assert provider_entered.wait(timeout=15)

            live_snapshot = _snapshot(path, operation_id)
            assert live_snapshot[0] == ("accepted", 1, operation_id)
            assert live_snapshot[1] == ("in_progress",)
            assert live_snapshot[2] == 0
            assert live_snapshot[3] == []
            assert live_snapshot[4] is None

            duplicate_status, duplicate = _request(
                second_url + CandidateScheduleActionWSGIApp.RESCHEDULE_PATH,
                method="POST",
                body=_body(),
            )
            assert duplicate_status == 202
            assert duplicate["outcome"] == "running"
            assert not second_plan_called.is_set()

            # The first provider commits the effect, then the injected provider
            # subclass terminates the entire OS process before the API can persist
            # operation success or transition the candidate event.
            release_provider.set()
            try:
                first_future.result(timeout=20)
            except OSError:
                pass
            else:
                raise AssertionError("The first HTTP request should be cut off by process exit.")

        first_process.join(timeout=20)
        assert not first_process.is_alive()
        assert first_process.exitcode == 73
        assert first_plan_calls.value == 1

        after_crash = _snapshot(path, operation_id)
        assert after_crash == (
            ("accepted", 1, operation_id),
            ("in_progress",),
            1,
            [(1, SandboxCalendarOutcome.SUCCESS.value)],
            ("reschedule", 0),
        )

        # A dead process cannot heartbeat its sidecar lease. Expire only that
        # lease so the second process can classify the durable IN_PROGRESS row.
        lease_connection = sqlite3.connect(lease_path)
        try:
            cursor = lease_connection.execute(
                """
                UPDATE candidate_schedule_execution_leases
                SET expires_at_epoch_ms = 0
                WHERE operation_id = ?
                """,
                (operation_id,),
            )
            assert cursor.rowcount == 1
            lease_connection.commit()
        finally:
            lease_connection.close()

        pending_status, pending = _request(
            second_url
            + CandidateScheduleActionWSGIApp.PENDING_PATH
            + "?event_id="
            + EVENT_ID,
            method="GET",
        )
        assert pending_status == 200
        assert pending == {
            "schema_version": 1,
            "outcome": "pending",
            "event_id": EVENT_ID,
            "state_version": 1,
            "start_at": target_start.isoformat(),
            "end_at": target_end.isoformat(),
            "timezone_name": ZONE,
        }
        assert _snapshot(path, operation_id) == (
            ("accepted", 1, operation_id),
            ("reconciliation_required",),
            1,
            [(1, SandboxCalendarOutcome.SUCCESS.value)],
            ("reschedule", 0),
        )

        source = _body()
        reconciliation = {
            key: source[key]
            for key in (
                "schema_version",
                "event_id",
                "state_version",
                "start_at",
                "end_at",
                "timezone_name",
            )
        }
        reconciliation.update(completed=True, independently_verified=True)
        reconcile_status, reconciled = _request(
            second_url + CandidateScheduleActionWSGIApp.RECONCILIATION_PATH,
            method="POST",
            body=reconciliation,
        )
        assert reconcile_status == 200
        assert reconciled["outcome"] == "completed"
        assert reconciled["event"]["event_id"] == EVENT_ID
        assert reconciled["event"]["status"] == "reschedule_requested"
        assert reconciled["event"]["state_version"] == 2

        replay_status, replay = _request(
            second_url + CandidateScheduleActionWSGIApp.RESCHEDULE_PATH,
            method="POST",
            body=_body(),
        )
        assert replay_status == 200
        assert replay["outcome"] == "completed"
        assert replay["event"]["state_version"] == 2

        assert _snapshot(path, operation_id) == (
            ("reschedule_requested", 2, None),
            ("succeeded",),
            1,
            [(1, SandboxCalendarOutcome.SUCCESS.value)],
            ("reschedule", 0),
        )
        assert first_plan_calls.value == 1
        assert not second_plan_called.is_set()
    finally:
        release_provider.set()
        _stop_process(first_process, first_stop)
        _stop_process(second_process, second_stop)
        for ready_queue in (first_ready, second_ready):
            if ready_queue is not None:
                ready_queue.close()
                ready_queue.join_thread()
