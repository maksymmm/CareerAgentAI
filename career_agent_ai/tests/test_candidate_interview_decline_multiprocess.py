"""Separate-process acceptance for candidate interview-decline recovery."""

from __future__ import annotations

import json
import multiprocessing
import queue
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from wsgiref.simple_server import WSGIRequestHandler, make_server

from career_agent_ai.application.api import CandidateScheduleDeclineWSGIApp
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
from career_agent_ai.tests.test_candidate_schedule_decisions import (
    EVENT_ID,
    OWNER,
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
    second_authenticated,
    second_observed_in_progress,
    second_plan_called,
    first_plan_calls,
):
    """Run one independent WSGI app and provider stack in a spawned process."""
    expected_operation_id = CandidateScheduleDeclineWSGIApp._operation_id(
        OWNER, EVENT_ID, 1
    )

    def resolve_bearer(token):
        if role == "second" and token == "owner-token":
            second_authenticated.set()
        return OWNER if token == "owner-token" else None

    def outcome_plan(operation_id, attempt_no):
        if role == "first":
            with first_plan_calls.get_lock():
                first_plan_calls.value += 1
            if operation_id != expected_operation_id or attempt_no != 1:
                raise AssertionError("The first process received an unexpected operation.")
            provider_entered.set()
            if not release_provider.wait(timeout=25):
                raise TimeoutError("The test did not release the first provider process.")
            return SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT

        second_plan_called.set()
        raise AssertionError(
            "The second process must not execute a duplicate calendar provider plan."
        )

    class ObservedCandidateApp(CandidateScheduleDeclineWSGIApp):
        def _open_stack(self):
            database, repository, service, operations = super()._open_stack()
            if role == "second":
                original_get_operation = service.get_operation

                def observe_operation(operation_id):
                    operation = original_get_operation(operation_id)
                    if (
                        operation_id == expected_operation_id
                        and operation is not None
                        and getattr(getattr(operation, "status", None), "value", None)
                        == "in_progress"
                    ):
                        second_observed_in_progress.set()
                    return operation

                service.get_operation = observe_operation
            return database, repository, service, operations

    server = None
    serving_thread = None
    try:
        app = ObservedCandidateApp(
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
        serving_thread = Thread(target=server.serve_forever, daemon=True)
        serving_thread.start()
        ready_queue.put(("ready", server.server_port))
        stop_event.wait(timeout=45)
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
        args=(
            str(database_path),
            role,
            ready_queue,
            stop_event,
            *shared,
        ),
    )
    process.start()
    try:
        state, value = ready_queue.get(timeout=20)
    except queue.Empty as exc:
        process.join(timeout=1)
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


def _request(url, *, method, body=None):
    """Send one authenticated request to a process-local candidate API."""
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


def _durable_snapshot(path, operation_id):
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
            SELECT action_type, status
            FROM external_action_operations
            WHERE operation_id = ?
            """,
            (operation_id,),
        ).fetchone()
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
        return event, operation, attempts, effect
    finally:
        connection.close()


def _stop_process(process, stop_event):
    stop_event.set()
    process.join(timeout=10)
    if process.is_alive():
        process.terminate()
        process.join(timeout=10)


def test_candidate_interview_decline_timeout_after_effect_is_single_winner_across_processes(
    tmp_path,
):
    """Two spawned API/provider processes share one durable decline effect."""
    path = tmp_path / "candidate-decline-separate-processes.sqlite"
    _seed(path, _event())

    # Pre-create every table so the second request performs only reads while the
    # first provider holds its own BEGIN IMMEDIATE transaction.
    database = SQLiteDatabase(str(path))
    try:
        SQLiteSchedulingRepository(database)
        SQLiteExternalActionOperationRepository(database)
        SQLiteSandboxCalendarProvider(database)
    finally:
        database.close()

    ctx = multiprocessing.get_context("spawn")
    provider_entered = ctx.Event()
    release_provider = ctx.Event()
    second_authenticated = ctx.Event()
    second_observed_in_progress = ctx.Event()
    second_plan_called = ctx.Event()
    first_plan_calls = ctx.Value("i", 0)
    shared = (
        provider_entered,
        release_provider,
        second_authenticated,
        second_observed_in_progress,
        second_plan_called,
        first_plan_calls,
    )

    first_process = second_process = None
    first_stop = second_stop = None
    first_ready = second_ready = None
    try:
        first_process, first_stop, first_ready, first_base = _start_process(
            ctx, path, "first", shared
        )
        second_process, second_stop, second_ready, second_base = _start_process(
            ctx, path, "second", shared
        )
        operation_id = CandidateScheduleDeclineWSGIApp._operation_id(
            OWNER, EVENT_ID, 1
        )
        decline_path = CandidateScheduleDeclineWSGIApp.DECLINE_PATH

        with ThreadPoolExecutor(max_workers=2) as executor:
            first_future = executor.submit(
                _request,
                first_base + decline_path,
                method="POST",
                body=_body(),
            )
            assert provider_entered.wait(timeout=15)

            second_future = executor.submit(
                _request,
                second_base + decline_path,
                method="POST",
                body=_body(),
            )
            assert second_authenticated.wait(timeout=15)
            assert second_observed_in_progress.wait(timeout=15)

            # The second process has read the durable live claim while the first
            # process is still inside the sandbox provider callback.
            release_provider.set()
            first_result = first_future.result(timeout=25)
            second_result = second_future.result(timeout=25)

        expected_pending = {
            "schema_version": 1,
            "outcome": "reconciliation_required",
            "event_id": EVENT_ID,
            "state_version": 1,
        }
        assert first_result == (202, expected_pending)
        assert second_result == (202, expected_pending)
        assert first_plan_calls.value == 1
        assert not second_plan_called.is_set()

        pending_status, pending_body = _request(
            second_base
            + CandidateScheduleDeclineWSGIApp.PENDING_PATH
            + "?event_id="
            + EVENT_ID,
            method="GET",
        )
        assert pending_status == 200
        assert pending_body == {
            "schema_version": 1,
            "outcome": "pending",
            "event_id": EVENT_ID,
            "state_version": 1,
        }

        reconcile_status, reconcile_body = _request(
            second_base + CandidateScheduleDeclineWSGIApp.RECONCILIATION_PATH,
            method="POST",
            body={
                "schema_version": 1,
                "event_id": EVENT_ID,
                "state_version": 1,
                "completed": True,
                "independently_verified": True,
            },
        )
        assert reconcile_status == 200
        assert reconcile_body["outcome"] == "completed"
        assert reconcile_body["event"]["status"] == "declined"
        assert reconcile_body["event"]["state_version"] == 2

        replay_status, replay_body = _request(
            second_base + decline_path,
            method="POST",
            body=_body(),
        )
        assert replay_status == 200
        assert replay_body == reconcile_body
        assert first_plan_calls.value == 1
        assert not second_plan_called.is_set()
        assert _durable_snapshot(path, operation_id) == (
            ("declined", 2, None),
            ("calendar.decline", "succeeded"),
            [(1, "timeout_after_effect")],
            ("decline", 0),
        )
    finally:
        release_provider.set()
        if first_process is not None and first_stop is not None:
            _stop_process(first_process, first_stop)
        if second_process is not None and second_stop is not None:
            _stop_process(second_process, second_stop)
        for ready_queue in (first_ready, second_ready):
            if ready_queue is not None:
                ready_queue.close()
                ready_queue.join_thread()

    assert first_process.exitcode == 0
    assert second_process.exitcode == 0
