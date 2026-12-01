"""Process-crash acceptance for pointerless candidate interview-decline recovery."""

from __future__ import annotations

import json
import multiprocessing
import os
import queue
import sqlite3
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from wsgiref.simple_server import WSGIRequestHandler, make_server

from career_agent_ai.application.api import CandidateScheduleDeclineWSGIApp
from career_agent_ai.application.external_actions.external_action_operation import (
    ExternalActionStatus,
)
from career_agent_ai.application.storage.sqlite_external_action_repository import (
    SQLiteExternalActionOperationRepository,
)
from career_agent_ai.application.storage.sqlite_sandbox_calendar_provider import (
    SandboxCalendarOutcome,
)
from career_agent_ai.tests.test_candidate_schedule_decisions import (
    Candidate,
    EVENT_ID,
    OWNER,
    _body,
    _event,
    _seed,
)


class QuietHandler(WSGIRequestHandler):
    """Suppress request logs from the loopback-only crash harness."""

    def log_message(self, format, *args):
        pass


def _serve_until_pointerless_terminal_write_crash(database_path, ready_queue, crash_event):
    """Exit after provider and event commits, before the operation terminal commit."""
    operation_id = CandidateScheduleDeclineWSGIApp._operation_id(OWNER, EVENT_ID, 1)
    original_transition = SQLiteExternalActionOperationRepository.transition

    def crash_before_terminal_persistence(
        repository,
        requested_operation_id,
        expected_status,
        status,
        *,
        result=None,
        error=None,
    ):
        if (
            requested_operation_id == operation_id
            and expected_status == ExternalActionStatus.IN_PROGRESS
            and status == ExternalActionStatus.SUCCEEDED
        ):
            # SchedulingService has already committed the declined event and cleared
            # its active pointer before ExternalActionService persists SUCCEEDED.
            crash_event.set()
            os._exit(73)
        return original_transition(
            repository,
            requested_operation_id,
            expected_status,
            status,
            result=result,
            error=error,
        )

    SQLiteExternalActionOperationRepository.transition = crash_before_terminal_persistence

    def successful_provider_plan(requested_operation_id, attempt_no):
        if requested_operation_id != operation_id or attempt_no != 1:
            raise AssertionError("Unexpected sandbox calendar operation or attempt.")
        return SandboxCalendarOutcome.SUCCESS

    app = CandidateScheduleDeclineWSGIApp(
        database_path=database_path,
        resolve_bearer=lambda token: OWNER if token == "owner-token" else None,
        outcome_plan=successful_provider_plan,
    )
    server = make_server("127.0.0.1", 0, app, handler_class=QuietHandler)
    try:
        ready_queue.put(("ready", server.server_port))
        server.serve_forever()
    except BaseException as exc:
        try:
            ready_queue.put(("error", repr(exc)))
        except Exception:
            pass
        raise
    finally:
        server.server_close()


def _post_decline_and_expect_process_disconnect(url):
    request = Request(
        url,
        data=json.dumps(_body(), separators=(",", ":")).encode("utf-8"),
        headers={
            "Authorization": "Bearer owner-token",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=15) as response:
            return response.status, json.loads(response.read())
    except HTTPError as error:
        return error.code, json.loads(error.read())
    except (URLError, ConnectionError, OSError):
        return None


def _durable_snapshot(path, operation_id):
    connection = sqlite3.connect(path)
    try:
        event = connection.execute(
            """
            SELECT status, version, active_action_operation_id
            FROM scheduling_events WHERE event_id = ?
            """,
            (EVENT_ID,),
        ).fetchone()
        operation = connection.execute(
            "SELECT status FROM external_action_operations WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
        intent_count = connection.execute(
            "SELECT COUNT(*) FROM sandbox_calendar_intents WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()[0]
        attempts = connection.execute(
            """
            SELECT attempt_no, outcome FROM sandbox_calendar_attempts
            WHERE operation_id = ? ORDER BY attempt_no
            """,
            (operation_id,),
        ).fetchall()
        effect = connection.execute(
            """
            SELECT action, replays, event_json FROM sandbox_calendar_effects
            WHERE operation_id = ?
            """,
            (operation_id,),
        ).fetchone()
        return event, operation, intent_count, attempts, effect
    finally:
        connection.close()


def test_pointerless_decline_recovers_after_real_process_crash(tmp_path):
    """A fresh runtime reconciles one committed decline without replaying its provider."""
    path = tmp_path / "candidate-decline-pointerless-process-crash.sqlite"
    _seed(path, _event())

    context = multiprocessing.get_context("spawn")
    ready_queue = context.Queue()
    crash_event = context.Event()
    process = context.Process(
        target=_serve_until_pointerless_terminal_write_crash,
        args=(str(path), ready_queue, crash_event),
    )
    process.start()
    try:
        try:
            state, value = ready_queue.get(timeout=20)
        except queue.Empty as exc:
            raise AssertionError("Crash-injection candidate API did not become ready.") from exc
        assert state == "ready", f"Crash-injection candidate API failed: {value!r}"

        result = _post_decline_and_expect_process_disconnect(
            "http://127.0.0.1:" + str(value) + CandidateScheduleDeclineWSGIApp.DECLINE_PATH
        )
        assert result is None, "The child must exit before returning an HTTP response."
        assert crash_event.wait(timeout=10), "The terminal-write crash point was not reached."
        process.join(timeout=10)
        assert not process.is_alive(), "The child process survived its injected hard crash."
        assert process.exitcode == 73
    finally:
        if process.is_alive():
            process.terminate()
            process.join(timeout=10)
        ready_queue.close()
        ready_queue.join_thread()

    operation_id = CandidateScheduleDeclineWSGIApp._operation_id(OWNER, EVENT_ID, 1)
    event, operation, intent_count, attempts, effect = _durable_snapshot(path, operation_id)
    assert event == ("declined", 2, None)
    assert operation == (ExternalActionStatus.IN_PROGRESS.value,)
    assert intent_count == 1
    assert attempts == [(1, SandboxCalendarOutcome.SUCCESS.value)]
    assert effect is not None
    assert effect[:2] == ("decline", 0)
    provider_event = json.loads(effect[2])
    assert provider_event["status"] == "declined"
    assert provider_event["version"] == 1

    def forbidden_provider_execution(*_args):
        raise AssertionError("Recovery must use durable PRESENT evidence, not execute again.")

    restarted = Candidate(path, forbidden_provider_execution)
    assert restarted.pending() == (
        "200 OK",
        {
            "schema_version": 1,
            "outcome": "pending",
            "event_id": EVENT_ID,
            "state_version": 1,
        },
    )
    assert _durable_snapshot(path, operation_id)[1] == (
        ExternalActionStatus.RECONCILIATION_REQUIRED.value,
    )

    assert restarted.reconcile(False) == (
        "409 Conflict",
        {"error": "provider_evidence_conflict"},
    )
    completed_status, completed = restarted.reconcile(True)
    assert completed_status == "200 OK"
    assert completed["outcome"] == "completed"
    assert completed["event"]["status"] == "declined"
    assert completed["event"]["state_version"] == 2

    # Replaying the original candidate approval returns the durable winner only.
    assert restarted.decline() == (completed_status, completed)
    event, operation, intent_count, attempts, effect = _durable_snapshot(path, operation_id)
    assert event == ("declined", 2, None)
    assert operation == (ExternalActionStatus.SUCCEEDED.value,)
    assert intent_count == 1
    assert attempts == [(1, SandboxCalendarOutcome.SUCCESS.value)]
    assert effect is not None and effect[:2] == ("decline", 0)
