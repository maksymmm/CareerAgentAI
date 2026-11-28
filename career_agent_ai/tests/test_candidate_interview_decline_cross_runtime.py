"""Cross-runtime candidate interview-decline idempotency and recovery acceptance."""

from __future__ import annotations

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from wsgiref.simple_server import WSGIRequestHandler, make_server

from career_agent_ai.application.api import CandidateScheduleDeclineWSGIApp
from career_agent_ai.application.storage.sqlite_sandbox_calendar_provider import (
    SandboxCalendarOutcome,
)
from career_agent_ai.tests.test_candidate_schedule_decisions import (
    EVENT_ID,
    OWNER,
    _body,
    _event,
    _seed,
)


class QuietHandler(WSGIRequestHandler):
    """Suppress request logs from the loopback-only integration servers."""

    def log_message(self, format, *args):
        pass


def _serve(app):
    """Start one independent candidate API instance behind a loopback listener."""
    server = make_server("127.0.0.1", 0, app, handler_class=QuietHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, f"http://127.0.0.1:{server.server_port}"


def _stop(server, thread) -> None:
    """Stop one loopback listener and wait for its serving thread to exit."""
    server.shutdown()
    thread.join(timeout=10)
    assert not thread.is_alive()
    server.server_close()


def _request(url: str, *, method: str, body: dict | None = None):
    """Send one authenticated request to the local candidate API."""
    headers = {"Authorization": "Bearer owner-token"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body, separators=(",", ":")).encode("utf-8")
    request = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(request, timeout=25) as response:
            return response.status, json.loads(response.read())
    except HTTPError as error:
        return error.code, json.loads(error.read())


def _durable_snapshot(path, operation_id: str):
    """Read the exact event, operation, attempt, and effect rows for one decline."""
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


def test_candidate_interview_decline_timeout_after_effect_is_single_winner_across_runtimes(
    tmp_path,
):
    """Two independent API instances reconcile one ambiguous decline without replay."""
    path = tmp_path / "candidate-decline-independent-runtimes.sqlite"
    _seed(path, _event())
    operation_id = CandidateScheduleDeclineWSGIApp._operation_id(
        OWNER, EVENT_ID, 1
    )

    provider_entered = Event()
    release_provider = Event()
    second_authenticated = Event()
    first_plan_calls = []
    second_plan_calls = []

    def timeout_after_effect(received_operation_id, attempt_no):
        first_plan_calls.append((received_operation_id, attempt_no))
        provider_entered.set()
        if not release_provider.wait(timeout=15):
            raise TimeoutError("The test did not release the first decline attempt.")
        return SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT

    def reject_second_attempt(received_operation_id, attempt_no):
        second_plan_calls.append((received_operation_id, attempt_no))
        raise AssertionError(
            "The duplicate runtime must not execute another calendar provider plan."
        )

    def resolve_first_bearer(token):
        return OWNER if token == "owner-token" else None

    def resolve_second_bearer(token):
        if token != "owner-token":
            return None
        second_authenticated.set()
        return OWNER

    first = CandidateScheduleDeclineWSGIApp(
        database_path=str(path),
        resolve_bearer=resolve_first_bearer,
        outcome_plan=timeout_after_effect,
    )
    second = CandidateScheduleDeclineWSGIApp(
        database_path=str(path),
        resolve_bearer=resolve_second_bearer,
        outcome_plan=reject_second_attempt,
    )

    first_server = first_thread = second_server = second_thread = None
    try:
        first_server, first_thread, first_base = _serve(first)
        second_server, second_thread, second_base = _serve(second)
        decline_path = CandidateScheduleDeclineWSGIApp.DECLINE_PATH

        with ThreadPoolExecutor(max_workers=2) as executor:
            first_future = executor.submit(
                _request,
                first_base + decline_path,
                method="POST",
                body=_body(),
            )
            assert provider_entered.wait(timeout=10)

            second_future = executor.submit(
                _request,
                second_base + decline_path,
                method="POST",
                body=_body(),
            )
            assert second_authenticated.wait(timeout=10)

            # The first provider has already been claimed and is held before it
            # commits its timeout-after-effect evidence. The duplicate request has
            # reached a separate authenticated API instance over the same database.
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
        assert first_plan_calls == [(operation_id, 1)]
        assert second_plan_calls == []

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

        # The second API instance performs independent provider-evidence lookup.
        # Its outcome plan is forbidden from running during reconciliation.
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
        assert reconcile_body["schema_version"] == 1
        assert reconcile_body["outcome"] == "completed"
        assert reconcile_body["event"]["event_id"] == EVENT_ID
        assert reconcile_body["event"]["status"] == "declined"
        assert reconcile_body["event"]["state_version"] == 2

        # An exact retry of the original candidate approval returns the durable
        # winner and still cannot invoke the second runtime's provider plan.
        replay_status, replay_body = _request(
            second_base + decline_path,
            method="POST",
            body=_body(),
        )
        assert replay_status == 200
        assert replay_body == reconcile_body
        assert first_plan_calls == [(operation_id, 1)]
        assert second_plan_calls == []

        event, operation, attempts, effect = _durable_snapshot(path, operation_id)
        assert event == ("declined", 2, None)
        assert operation == ("calendar.decline", "succeeded")
        assert attempts == [(1, "timeout_after_effect")]
        assert effect == ("decline", 0)
    finally:
        release_provider.set()
        if second_server is not None:
            _stop(second_server, second_thread)
        if first_server is not None:
            _stop(first_server, first_thread)
