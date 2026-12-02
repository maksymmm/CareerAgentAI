from __future__ import annotations

from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
import multiprocessing
import sqlite3

import pytest

from career_agent_ai.application.external_actions import (
    ExternalActionService,
    ExternalActionStatus,
)
from career_agent_ai.application.runtime.composition import RuntimeCandidateApp
from career_agent_ai.application.scheduling import (
    ScheduleEvent,
    ScheduleEventType,
    ScheduleStatus,
    SchedulingService,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_external_action_repository import (
    SQLiteExternalActionOperationRepository,
)
from career_agent_ai.application.storage.sqlite_sandbox_calendar_provider import (
    SandboxCalendarOutcome,
    SQLiteSandboxCalendarProvider,
)
from career_agent_ai.application.storage.sqlite_scheduling_repository import (
    SQLiteSchedulingRepository,
)


def _timeout_after_effect(_operation_id: str, attempt: int) -> SandboxCalendarOutcome:
    if attempt != 1:
        raise AssertionError("candidate action must make exactly one provider attempt")
    return SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT


def _unexpected_provider_call(
    _operation_id: str, _attempt: int
) -> SandboxCalendarOutcome:
    raise AssertionError("evidence-only reconciliation must not call the provider")


def _candidate_calendar_action_worker(path: str, payload: dict, result_queue) -> None:
    runtime = RuntimeCandidateApp(
        database_path=path,
        jobs=(),
        resolve_bearer=lambda token: {"secret": "candidate-1"}.get(token),
        sandbox_calendar_outcome_plan=_timeout_after_effect,
    )
    try:
        result_queue.put(
            _json_request(
                runtime,
                path="/v1/candidate/schedule-event/decision",
                payload=payload,
            )
        )
    except BaseException as exc:
        result_queue.put({"worker_error": f"{type(exc).__name__}: {exc}"})
        raise
    finally:
        runtime.close()


def _json_request(app, *, path: str, payload: dict, token: str = "secret"):
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    environ = {
        "REQUEST_METHOD": "POST",
        "PATH_INFO": path,
        "QUERY_STRING": "",
        "CONTENT_LENGTH": str(len(body)),
        "CONTENT_TYPE": "application/json",
        "HTTP_AUTHORIZATION": f"Bearer {token}",
        "wsgi.input": BytesIO(body),
    }
    captured = {}

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = headers

    response = b"".join(app(environ, start_response))
    return (captured["status"], captured["headers"]), (
        None if not response else json.loads(response)
    )


def _headers_dict(headers):
    return dict(headers)


def _seed_candidate_event(path):
    database = SQLiteDatabase(str(path))
    events = SQLiteSchedulingRepository(database)
    start = datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)
    event = ScheduleEvent(
        event_id="interview-attempt-history",
        candidate_id="candidate-1",
        employer_name="Sandbox GmbH",
        event_type=ScheduleEventType.INTERVIEW,
        location="Sandbox video room",
        start_at=start,
        end_at=start + timedelta(hours=1),
        timezone_name="Europe/Berlin",
    )
    events.create(event)
    operations = SQLiteExternalActionOperationRepository(database)
    provider = SQLiteSandboxCalendarProvider(database, _timeout_after_effect)
    external = ExternalActionService(
        operations, SchedulingService.action_adapter(provider, events)
    )
    SchedulingService(events, provider, external, require_provider_evidence=True)
    database.close()
    return event


@pytest.mark.parametrize(
    ("decision_name", "action_type"),
    [
        ("accept", "calendar.accept"),
        ("decline", "calendar.decline"),
        ("reschedule", "calendar.reschedule"),
    ],
)
@pytest.mark.parametrize("corruption", ["attempt_gap", "effect_without_terminal_attempt"])
def test_candidate_reconciliation_rejects_malformed_calendar_attempt_history_across_processes(
    tmp_path, decision_name, action_type, corruption
):
    """Neither candidate attestation can turn a malformed provider ledger into evidence."""
    path = tmp_path / f"calendar-attempt-history-{decision_name}-{corruption}.sqlite"
    event = _seed_candidate_event(path)

    decision = {
        "schema_version": 1,
        "event_id": event.event_id,
        "state_version": 1,
        "decision": decision_name,
        "confirm": True,
    }
    if decision_name == "reschedule":
        decision.update(
            start_at="2026-12-10T10:00:00+01:00",
            end_at="2026-12-10T11:00:00+01:00",
            timezone_name="Europe/Berlin",
        )

    context = multiprocessing.get_context("spawn")
    result_queue = context.Queue()
    worker = context.Process(
        target=_candidate_calendar_action_worker,
        args=(str(path), decision, result_queue),
    )
    worker.start()
    worker.join(timeout=20)
    if worker.is_alive():
        worker.terminate()
        worker.join(timeout=5)
    assert worker.exitcode == 0
    worker_result = result_queue.get(timeout=5)
    result_queue.close()
    assert not isinstance(worker_result, dict) or "worker_error" not in worker_result
    assert worker_result[0][0] == "202 Accepted"
    assert worker_result[1] == {
        "schema_version": 1,
        "outcome": "reconciliation_required",
    }

    connection = sqlite3.connect(path)
    try:
        operation_row = connection.execute(
            "SELECT operation_id, status FROM external_action_operations "
            "WHERE resource_id = ? AND action_type = ?",
            (event.event_id, action_type),
        ).fetchone()
        assert operation_row is not None
        operation_id, operation_status = operation_row
        assert operation_status == ExternalActionStatus.RECONCILIATION_REQUIRED.value
        original_attempt = connection.execute(
            "SELECT attempt_no, outcome FROM sandbox_calendar_attempts "
            "WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
        assert original_attempt == (
            1,
            SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT.value,
        )
        if corruption == "attempt_gap":
            connection.execute(
                "UPDATE sandbox_calendar_attempts SET attempt_no = 2 "
                "WHERE operation_id = ?",
                (operation_id,),
            )
        else:
            connection.execute(
                "UPDATE sandbox_calendar_attempts SET outcome = ? "
                "WHERE operation_id = ?",
                (SandboxCalendarOutcome.NO_EFFECT.value, operation_id),
            )
        connection.commit()
    finally:
        connection.close()

    runtime = RuntimeCandidateApp(
        database_path=str(path),
        jobs=(),
        resolve_bearer=lambda token: {"secret": "candidate-1"}.get(token),
        sandbox_calendar_outcome_plan=_unexpected_provider_call,
    )
    try:
        for completed in (True, False):
            (status, headers), result = _json_request(
                runtime,
                path="/v1/candidate/schedule-action/reconcile",
                payload={**decision, "completed": completed},
            )
            assert status == "409 Conflict"
            assert _headers_dict(headers)["Cache-Control"] == "no-store"
            assert result == {"error": "schedule_action_conflict"}
    finally:
        runtime.close()

    check = sqlite3.connect(path)
    try:
        event_row = check.execute(
            "SELECT status, version, active_action_operation_id "
            "FROM scheduling_events WHERE event_id = ?",
            (event.event_id,),
        ).fetchone()
        operation = check.execute(
            "SELECT status, resource_id FROM external_action_operations "
            "WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
        attempts = check.execute(
            "SELECT attempt_no, outcome FROM sandbox_calendar_attempts "
            "WHERE operation_id = ?",
            (operation_id,),
        ).fetchall()
        effects = check.execute(
            "SELECT COUNT(*), COALESCE(SUM(replays), 0) "
            "FROM sandbox_calendar_effects WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
    finally:
        check.close()

    expected_attempt = (
        (2, SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT.value)
        if corruption == "attempt_gap"
        else (1, SandboxCalendarOutcome.NO_EFFECT.value)
    )
    assert event_row == ("proposed", 1, operation_id)
    assert operation == (
        ExternalActionStatus.RECONCILIATION_REQUIRED.value,
        event.event_id,
    )
    assert attempts == [expected_attempt]
    assert effects == (1, 0)
