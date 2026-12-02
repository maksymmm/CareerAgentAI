from __future__ import annotations

from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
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
from career_agent_ai.application.storage.sqlite_candidate_schedule import (
    SQLiteCandidateSchedule,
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

OWNER = "candidate-1"
EVENT_ID = "interview-reschedule-integrity"
DECISION_PATH = "/v1/candidate/schedule-event/decision"
RECONCILE_PATH = "/v1/candidate/schedule-action/reconcile"


def _event() -> ScheduleEvent:
    start = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
    return ScheduleEvent(
        event_id=EVENT_ID,
        candidate_id=OWNER,
        employer_name="Sandbox GmbH",
        event_type=ScheduleEventType.INTERVIEW,
        location="Sandbox video room",
        start_at=start,
        end_at=start + timedelta(hours=1),
        timezone_name="Europe/Berlin",
        status=ScheduleStatus.PROPOSED,
        provider_event_id="sandbox-calendar-event",
        application_id="application-1",
        version=1,
        created_at=datetime(2026, 11, 20, tzinfo=timezone.utc),
        updated_at=datetime(2026, 11, 20, tzinfo=timezone.utc),
    )


def _decision() -> dict[str, object]:
    return {
        "schema_version": 1,
        "event_id": EVENT_ID,
        "state_version": 1,
        "decision": "reschedule",
        "confirm": True,
        "start_at": "2026-12-10T10:00:00+01:00",
        "end_at": "2026-12-10T11:00:00+01:00",
        "timezone_name": "Europe/Berlin",
    }


def _seed(path) -> None:
    database = SQLiteDatabase(str(path))
    try:
        SQLiteSchedulingRepository(database).create(_event())
    finally:
        database.close()


def _timeout_after_effect(_operation_id: str, attempt: int) -> SandboxCalendarOutcome:
    if attempt != 1:
        raise AssertionError("one candidate reschedule must make one provider attempt")
    return SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT


def _interrupted_before_effect(
    _operation_id: str, attempt: int
) -> SandboxCalendarOutcome:
    if attempt != 1:
        raise AssertionError("one candidate reschedule must make one provider attempt")
    return SandboxCalendarOutcome.INTERRUPTED_BEFORE_EFFECT


def _unexpected_provider_call(_operation_id: str, _attempt: int) -> SandboxCalendarOutcome:
    raise AssertionError("reconciliation must verify evidence without provider execution")


def _request(app, *, path: str, payload: dict[str, object]):
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    captured: dict[str, object] = {}
    environ = {
        "REQUEST_METHOD": "POST",
        "PATH_INFO": path,
        "QUERY_STRING": "",
        "CONTENT_LENGTH": str(len(body)),
        "CONTENT_TYPE": "application/json",
        "HTTP_AUTHORIZATION": "Bearer synthetic-candidate-token",
        "wsgi.input": BytesIO(body),
    }

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = headers

    response = b"".join(app(environ, start_response))
    return (
        captured["status"],
        dict(captured["headers"]),
        None if not response else json.loads(response),
    )


def _runtime(path, plan):
    return RuntimeCandidateApp(
        database_path=str(path),
        jobs=(),
        resolve_bearer=lambda token: {
            "synthetic-candidate-token": OWNER
        }.get(token),
        sandbox_calendar_outcome_plan=plan,
    )


def _start_ambiguous_reschedule(path, plan=_timeout_after_effect) -> str:
    _seed(path)
    runtime = _runtime(path, plan)
    try:
        status, _headers, body = _request(
            runtime, path=DECISION_PATH, payload=_decision()
        )
    finally:
        runtime.close()
    assert status == "202 Accepted"
    assert body == {
        "schema_version": 1,
        "outcome": "reconciliation_required",
    }
    connection = sqlite3.connect(path)
    try:
        row = connection.execute(
            "SELECT operation_id FROM external_action_operations "
            "WHERE resource_id = ? AND action_type = 'calendar.reschedule'",
            (EVENT_ID,),
        ).fetchone()
        assert row is not None
        return row[0]
    finally:
        connection.close()


def _corrupt_provider_event(path, operation_id: str, corruption: str) -> None:
    connection = sqlite3.connect(path)
    try:
        row = connection.execute(
            "SELECT event_json FROM sandbox_calendar_effects WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
        assert row is not None
        event = json.loads(row[0])
        if corruption == "event_identity":
            event["event_id"] = "another-interview"
        elif corruption == "different_target":
            event["start_at"] = "2026-12-10T10:00:00+00:00"
            event["end_at"] = "2026-12-10T11:00:00+00:00"
        elif corruption == "same_instant_wrong_start_offset":
            event["start_at"] = "2026-12-10T11:00:00+02:00"
        elif corruption == "same_instant_wrong_end_offset":
            event["end_at"] = "2026-12-10T12:00:00+02:00"
        elif corruption == "timezone_identity":
            event["timezone_name"] = "Europe/Paris"
        else:
            raise AssertionError(f"unknown corruption: {corruption}")
        encoded = json.dumps(
            event, ensure_ascii=False, separators=(",", ":"), sort_keys=True
        )
        connection.execute(
            "UPDATE sandbox_calendar_effects SET event_json = ? WHERE operation_id = ?",
            (encoded, operation_id),
        )
        connection.commit()
    finally:
        connection.close()


def _assert_absent_state_unchanged(path, operation_id: str) -> None:
    connection = sqlite3.connect(path)
    try:
        event = connection.execute(
            "SELECT status, version, start_at, end_at, timezone_name, "
            "active_action_operation_id FROM scheduling_events WHERE event_id = ?",
            (EVENT_ID,),
        ).fetchone()
        assert event == (
            "proposed",
            1,
            "2026-12-08T09:00:00+00:00",
            "2026-12-08T10:00:00+00:00",
            "Europe/Berlin",
            operation_id,
        )
        operation = connection.execute(
            "SELECT status FROM external_action_operations WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
        assert operation == (ExternalActionStatus.RECONCILIATION_REQUIRED.value,)
        attempts = connection.execute(
            "SELECT attempt_no, outcome FROM sandbox_calendar_attempts "
            "WHERE operation_id = ?",
            (operation_id,),
        ).fetchall()
        assert attempts == [
            (1, SandboxCalendarOutcome.INTERRUPTED_BEFORE_EFFECT.value)
        ]
        effects = connection.execute(
            "SELECT COUNT(*), COALESCE(SUM(replays), 0) "
            "FROM sandbox_calendar_effects WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
        assert effects == (0, 0)
    finally:
        connection.close()


def _assert_durable_state_unchanged(path, operation_id: str) -> None:
    connection = sqlite3.connect(path)
    try:
        event = connection.execute(
            "SELECT status, version, start_at, end_at, timezone_name, "
            "active_action_operation_id FROM scheduling_events WHERE event_id = ?",
            (EVENT_ID,),
        ).fetchone()
        assert event == (
            "proposed",
            1,
            "2026-12-08T09:00:00+00:00",
            "2026-12-08T10:00:00+00:00",
            "Europe/Berlin",
            operation_id,
        )
        operation = connection.execute(
            "SELECT status FROM external_action_operations WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
        assert operation == (ExternalActionStatus.RECONCILIATION_REQUIRED.value,)
        attempts = connection.execute(
            "SELECT attempt_no, outcome FROM sandbox_calendar_attempts "
            "WHERE operation_id = ?",
            (operation_id,),
        ).fetchall()
        assert attempts == [(1, SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT.value)]
        effects = connection.execute(
            "SELECT COUNT(*), COALESCE(SUM(replays), 0) "
            "FROM sandbox_calendar_effects WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
        assert effects == (1, 0)
    finally:
        connection.close()


@pytest.mark.parametrize(
    "corruption",
    [
        "event_identity",
        "different_target",
        "same_instant_wrong_start_offset",
        "same_instant_wrong_end_offset",
        "timezone_identity",
    ],
)
def test_candidate_reschedule_reconciliation_rejects_corrupted_target_after_restart(
    tmp_path, corruption
):
    """Provider evidence must preserve target identity and canonical UTC offsets."""
    path = tmp_path / f"reschedule-target-{corruption}.sqlite"
    operation_id = _start_ambiguous_reschedule(path)
    _corrupt_provider_event(path, operation_id, corruption)
    _assert_durable_state_unchanged(path, operation_id)

    runtime = _runtime(path, _unexpected_provider_call)
    try:
        for completed in (True, False):
            status, headers, body = _request(
                runtime,
                path=RECONCILE_PATH,
                payload={**_decision(), "completed": completed},
            )
            assert status == "409 Conflict"
            assert headers["Cache-Control"] == "no-store"
            assert body == {"error": "schedule_action_conflict"}
            _assert_durable_state_unchanged(path, operation_id)
    finally:
        runtime.close()


def test_valid_reschedule_evidence_reconciles_after_restart_without_replay(tmp_path):
    path = tmp_path / "valid-reschedule-evidence.sqlite"
    operation_id = _start_ambiguous_reschedule(path)
    runtime = _runtime(path, _unexpected_provider_call)
    try:
        status, headers, body = _request(
            runtime,
            path=RECONCILE_PATH,
            payload={**_decision(), "completed": True},
        )
        assert status == "200 OK"
        assert headers["Cache-Control"] == "no-store"
        assert body == {"schema_version": 1, "outcome": "completed"}
    finally:
        runtime.close()

    connection = sqlite3.connect(path)
    try:
        event = connection.execute(
            "SELECT status, version, start_at, end_at, timezone_name, "
            "active_action_operation_id FROM scheduling_events WHERE event_id = ?",
            (EVENT_ID,),
        ).fetchone()
        assert event == (
            "reschedule_requested",
            2,
            "2026-12-10T09:00:00+00:00",
            "2026-12-10T10:00:00+00:00",
            "Europe/Berlin",
            None,
        )
        operation = connection.execute(
            "SELECT status FROM external_action_operations WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
        assert operation == (ExternalActionStatus.SUCCEEDED.value,)
        attempts = connection.execute(
            "SELECT attempt_no, outcome FROM sandbox_calendar_attempts "
            "WHERE operation_id = ?",
            (operation_id,),
        ).fetchall()
        assert attempts == [(1, SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT.value)]
        effects = connection.execute(
            "SELECT COUNT(*), COALESCE(SUM(replays), 0) "
            "FROM sandbox_calendar_effects WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
        assert effects == (1, 0)
    finally:
        connection.close()


def test_durable_reschedule_intent_rejects_equivalent_non_utc_offset_after_restart(
    tmp_path,
):
    """A same-instant alternate offset is not a canonical persisted target."""
    path = tmp_path / "corrupted-reschedule-intent.sqlite"
    operation_id = _start_ambiguous_reschedule(path, _interrupted_before_effect)
    connection = sqlite3.connect(path)
    try:
        row = connection.execute(
            "SELECT payload_json FROM external_action_operations WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
        assert row is not None
        payload = json.loads(row[0])
        payload["start_at"] = "2026-12-10T11:00:00+02:00"
        connection.execute(
            "UPDATE external_action_operations SET payload_json = ? WHERE operation_id = ?",
            (
                json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True),
                operation_id,
            ),
        )
        connection.commit()
    finally:
        connection.close()

    with pytest.raises(ValueError, match="Persisted candidate schedule action is malformed"):
        SQLiteCandidateSchedule(str(path)).get_pending_action(
            EVENT_ID, user_id=OWNER
        )

    database = SQLiteDatabase(str(path))
    try:
        events = SQLiteSchedulingRepository(database)
        operations = SQLiteExternalActionOperationRepository(database)
        provider = SQLiteSandboxCalendarProvider(database, _unexpected_provider_call)
        service = SchedulingService(
            events,
            provider,
            ExternalActionService(
                operations, SchedulingService.action_adapter(provider, events)
            ),
            require_provider_evidence=True,
        )
        for completed in (True, False):
            with pytest.raises(ValueError, match="canonical UTC offset"):
                service.resolve_reconciliation(operation_id, completed=completed)
    finally:
        database.close()

    _assert_absent_state_unchanged(path, operation_id)
