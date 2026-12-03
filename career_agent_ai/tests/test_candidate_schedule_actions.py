"""Candidate calendar decision HTTP and SQLite sandbox regressions."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
import sqlite3

import pytest

from career_agent_ai.application.api.candidate_schedule_actions import (
    CandidateScheduleActionWSGIApp,
    candidate_schedule_action_openapi_paths,
)
from career_agent_ai.application.api.candidate_approval_api import (
    candidate_approval_openapi_document,
)
from career_agent_ai.application.external_actions.external_action_operation import (
    ExternalActionOperation,
)
from career_agent_ai.application.external_actions.external_action_repository import (
    OperationConflictError,
)
from career_agent_ai.application.storage.sqlite_external_action_repository import (
    SQLiteExternalActionOperationRepository,
)
from career_agent_ai.application.scheduling import (
    ScheduleEvent,
    ScheduleEventType,
    ScheduleStatus,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_scheduling_repository import (
    SQLiteSchedulingRepository,
)
from career_agent_ai.application.storage.sqlite_sandbox_calendar_provider import (
    SandboxCalendarOutcome,
)

OWNER = "candidate-1"
EVENT_ID = "interview-1"
TOKENS = {"owner-token": OWNER, "foreign-token": "candidate-2"}
START = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)


def _event(*, candidate_id: str = OWNER, version: int = 1, status=ScheduleStatus.PROPOSED):
    """Build one deterministic synthetic interview event."""
    return ScheduleEvent(
        event_id=EVENT_ID,
        candidate_id=candidate_id,
        employer_name="Sandbox GmbH",
        event_type=ScheduleEventType.INTERVIEW,
        location="Sandbox video room",
        start_at=START,
        end_at=START + timedelta(hours=1),
        timezone_name="Europe/Berlin",
        status=status,
        provider_event_id="sandbox-" + EVENT_ID,
        application_id="application-1",
        version=version,
        created_at=datetime(2026, 11, 20, tzinfo=timezone.utc),
        updated_at=datetime(2026, 11, 20, tzinfo=timezone.utc),
    )


def _seed(path, event=None):
    """Create the existing scheduling schema and one synthetic event."""
    database = SQLiteDatabase(str(path))
    try:
        SQLiteSchedulingRepository(database).create(event or _event())
    finally:
        database.close()


def _body(decision="accept", **overrides):
    """Build a strict candidate decision request."""
    return {
        "schema_version": 1,
        "event_id": EVENT_ID,
        "state_version": 1,
        "decision": decision,
        "confirm": True,
        **overrides,
    }


def _app(path, plan=None):
    """Compose the action route with a harmless fallback WSGI app."""
    def delegate(_environ, start_response):
        body = b'{"error":"delegated"}'
        start_response(
            "404 Not Found",
            [("Content-Type", "application/json"), ("Content-Length", str(len(body)))],
        )
        return [body]

    return CandidateScheduleActionWSGIApp(
        delegate,
        database_path=str(path),
        resolve_bearer=TOKENS.get,
        outcome_plan=plan,
    )


def _request(app, *, body=None, raw=None, token="owner-token", method="POST",
             path=CandidateScheduleActionWSGIApp.PATH, query="", content_type="application/json",
             stream=None, content_length=None):
    """Send one request through the real WSGI action boundary."""
    encoded = raw if raw is not None else json.dumps(body).encode("utf-8")
    statuses = []
    headers_seen = []
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "QUERY_STRING": query,
        "CONTENT_TYPE": content_type,
        "CONTENT_LENGTH": str(len(encoded)) if content_length is None else content_length,
        "wsgi.input": BytesIO(encoded) if stream is None else stream,
    }
    if token is not None:
        environ["HTTP_AUTHORIZATION"] = "Bearer " + token
    response = b"".join(
        app(environ, lambda status, headers: (statuses.append(status), headers_seen.extend(headers)))
    )
    payload = json.loads(response) if response else None
    return statuses[0], dict(headers_seen), payload


def _counts(path):
    """Return durable sandbox attempt and effect counts."""
    connection = sqlite3.connect(path)
    try:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        attempts = (
            connection.execute("SELECT COUNT(*) FROM sandbox_calendar_attempts").fetchone()[0]
            if "sandbox_calendar_attempts" in tables else 0
        )
        effects = (
            connection.execute("SELECT COUNT(*) FROM sandbox_calendar_effects").fetchone()[0]
            if "sandbox_calendar_effects" in tables else 0
        )
        return attempts, effects
    finally:
        connection.close()


def _stored_event(path):
    """Read the synthetic event state after an action."""
    connection = sqlite3.connect(path)
    try:
        return connection.execute(
            "SELECT status, version, start_at, end_at, timezone_name "
            "FROM scheduling_events WHERE event_id = ?",
            (EVENT_ID,),
        ).fetchone()
    finally:
        connection.close()


@pytest.mark.parametrize(
    ("decision", "expected_status"),
    [
        ("accept", "accepted"),
        ("decline", "declined"),
        ("reschedule", "reschedule_requested"),
    ],
)
def test_candidate_decision_executes_once_and_replays_without_provider_reexecution(
    tmp_path, decision, expected_status
):
    path = tmp_path / f"{decision}.sqlite"
    _seed(path)
    app = _app(path)
    body = _body(
        decision,
        **(
            {
                "start_at": "2026-12-10T10:00:00+01:00",
                "end_at": "2026-12-10T11:00:00+01:00",
                "timezone_name": "Europe/Berlin",
            } if decision == "reschedule" else {}
        ),
    )

    status, headers, payload = _request(app, body=body)
    assert status == "200 OK"
    assert headers["Cache-Control"] == "no-store"
    assert payload == {"schema_version": 1, "outcome": "completed"}
    assert "operation_id" not in payload
    assert "provider_event_id" not in json.dumps(payload)

    stored = _stored_event(path)
    assert stored[0] == expected_status
    assert stored[1] == 2
    if decision == "reschedule":
        assert stored[2] == "2026-12-10T09:00:00+00:00"
        assert stored[3] == "2026-12-10T10:00:00+00:00"
        assert stored[4] == "Europe/Berlin"

    assert _counts(path) == (1, 1)
    replay_status, _, replay = _request(app, body=body)
    assert replay_status == "200 OK"
    assert replay == payload
    assert _counts(path) == (1, 1)


def test_candidate_decision_rejects_stale_version_before_provider_effect_or_intent(tmp_path):
    path = tmp_path / "stale.sqlite"
    _seed(path, _event(version=2))
    status, _, payload = _request(_app(path), body=_body(state_version=1))
    assert status == "409 Conflict"
    assert payload == {"error": "approval_conflict"}
    assert _counts(path) == (0, 0)
    connection = sqlite3.connect(path)
    try:
        assert connection.execute(
            "SELECT COUNT(*) FROM external_action_operations"
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM sandbox_calendar_intents"
        ).fetchone()[0] == 0
    finally:
        connection.close()


def test_candidate_decision_fences_version_advance_after_owner_snapshot(monkeypatch, tmp_path):
    """The service version fence wins if a writer advances after the read-only owner gate."""
    from career_agent_ai.application.storage.sqlite_candidate_schedule import SQLiteCandidateSchedule

    path = tmp_path / "raced-version.sqlite"
    _seed(path)
    original = SQLiteCandidateSchedule.get_snapshot

    def advance_after_snapshot(self, event_id, *, user_id):
        snapshot = original(self, event_id, user_id=user_id)
        database = SQLiteDatabase(str(path))
        try:
            database.connection.execute(
                "UPDATE scheduling_events SET version = version + 1 WHERE event_id = ?",
                (event_id,),
            )
            database.connection.commit()
        finally:
            database.close()
        return snapshot

    monkeypatch.setattr(SQLiteCandidateSchedule, "get_snapshot", advance_after_snapshot)
    status, _, payload = _request(_app(path), body=_body(state_version=1))
    assert status == "409 Conflict"
    assert payload == {"error": "approval_conflict"}
    assert _counts(path) == (0, 0)
    connection = sqlite3.connect(path)
    try:
        assert connection.execute(
            "SELECT COUNT(*) FROM external_action_operations"
        ).fetchone()[0] == 0
    finally:
        connection.close()


def test_candidate_decision_rejects_prepared_replay_after_source_version_advanced(tmp_path):
    """A durable PREPARED intent cannot execute against a newer event version."""
    path = tmp_path / "prepared-stale.sqlite"
    _seed(path)
    body = _body()
    decision = CandidateScheduleActionWSGIApp._validate_payload(body)
    operation_id = CandidateScheduleActionWSGIApp._operation_id(OWNER, decision)

    database = SQLiteDatabase(str(path))
    try:
        event = SQLiteSchedulingRepository(database).get(EVENT_ID)
        assert event is not None
        operations = SQLiteExternalActionOperationRepository(database)
        operations.create(
            ExternalActionOperation(
                operation_id=operation_id,
                action_type="calendar.accept",
                payload={
                    "event_id": EVENT_ID,
                    "event_version": event.version,
                    "event_start_at": event.start_at.isoformat(),
                    "event_end_at": event.end_at.isoformat(),
                    "event_timezone_name": event.timezone_name,
                    "event_status": event.status.value,
                },
            )
        )
        database.connection.execute(
            "UPDATE scheduling_events SET version = version + 1 WHERE event_id = ?",
            (EVENT_ID,),
        )
        database.connection.commit()
    finally:
        database.close()

    status, _, payload = _request(_app(path), body=body)
    assert status == "409 Conflict"
    assert payload == {"error": "approval_conflict"}
    assert _counts(path) == (0, 0)
    connection = sqlite3.connect(path)
    try:
        row = connection.execute(
            "SELECT status FROM external_action_operations WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
        assert row == ("failed",)
    finally:
        connection.close()


def test_candidate_decision_hides_foreign_events_without_provider_initialization(tmp_path):
    path = tmp_path / "foreign.sqlite"
    _seed(path, _event(candidate_id="candidate-2"))
    status, _, payload = _request(_app(path), body=_body(), token="owner-token")
    assert status == "404 Not Found"
    assert payload == {"error": "not_found"}
    assert _counts(path) == (0, 0)


@pytest.mark.parametrize(
    "body",
    [
        {**_body(), "operation_id": "caller-controlled"},
        {**_body(), "provider_event_id": "forged"},
        {**_body(), "candidate_id": OWNER},
        {**_body(), "confirm": False},
        {**_body(), "state_version": True},
        {**_body(), "state_version": 1.5},
        {**_body(), "state_version": (1 << 63)},
        {**_body(), "decision": "delete"},
        {**_body("reschedule"), "start_at": "2026-12-10T10:00:00"},
        {**_body("reschedule"), "start_at": "2026-12-10T10:00:00+01:00",
         "end_at": None, "timezone_name": "Not/A_Zone"},
        {**_body("reschedule"), "start_at": "2026-12-10T10:00:00+02:00",
         "end_at": None, "timezone_name": "Europe/Berlin"},
        {**_body("reschedule"), "start_at": "2026-12-10T10:00:00+01:00",
         "end_at": "2026-12-10T11:00:00+02:00", "timezone_name": "Europe/Berlin"},
        {**_body("accept"), "start_at": "2026-12-10T10:00:00+01:00"},
    ],
)
def test_candidate_decision_rejects_invalid_or_identity_bearing_payloads(tmp_path, body):
    path = tmp_path / "invalid.sqlite"
    _seed(path)
    status, _, payload = _request(_app(path), body=body)
    assert status == "400 Bad Request"
    assert payload == {"error": "invalid_request"}
    assert _counts(path) == (0, 0)


def test_candidate_decision_rejects_duplicate_json_members(tmp_path):
    path = tmp_path / "duplicate.sqlite"
    _seed(path)
    raw = (
        b'{"schema_version":1,"event_id":"interview-1","state_version":1,'
        b'"decision":"accept","decision":"decline","confirm":true}'
    )
    status, _, payload = _request(_app(path), raw=raw)
    assert status == "400 Bad Request"
    assert payload == {"error": "invalid_request"}
    assert _counts(path) == (0, 0)


def test_candidate_decision_authenticates_before_reading_request_body(tmp_path):
    path = tmp_path / "unauthorized.sqlite"
    _seed(path)

    class ForbiddenBody:
        def read(self, _length):
            raise AssertionError("unauthenticated body must not be read")

    status, headers, payload = _request(
        _app(path), token="invalid", stream=ForbiddenBody(), content_length="100"
    )
    assert status == "401 Unauthorized"
    assert headers["WWW-Authenticate"] == "Bearer"
    assert payload == {"error": "unauthorized"}
    assert _counts(path) == (0, 0)


def test_candidate_decision_requires_exact_post_and_no_query_parameters(tmp_path):
    path = tmp_path / "method.sqlite"
    _seed(path)
    app = _app(path)
    status, headers, payload = _request(app, method="GET")
    assert status == "405 Method Not Allowed"
    assert headers["Allow"] == "POST"
    assert payload == {"error": "method_not_allowed"}
    status, _, payload = _request(app, body=_body(), query="event_id=other")
    assert status == "400 Bad Request"
    assert payload == {"error": "invalid_request"}
    assert _counts(path) == (0, 0)


def test_candidate_decision_returns_202_and_never_replays_ambiguous_provider_effect(tmp_path):
    path = tmp_path / "ambiguous.sqlite"
    _seed(path)

    def plan(_operation_id, _attempt):
        return SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT

    app = _app(path, plan)
    body = _body()
    status, _, payload = _request(app, body=body)
    assert status == "202 Accepted"
    assert payload == {"schema_version": 1, "outcome": "reconciliation_required"}
    assert _counts(path) == (1, 1)

    replay_status, _, replay = _request(app, body=body)
    assert replay_status == "202 Accepted"
    assert replay == payload
    assert _counts(path) == (1, 1)


def test_candidate_decision_maps_durable_operation_cas_conflict_to_sanitized_409(
    monkeypatch, tmp_path
):
    path = tmp_path / "operation-conflict.sqlite"
    _seed(path)

    def conflict(self, *_args, **_kwargs):
        raise OperationConflictError("operation was concurrently claimed")

    monkeypatch.setattr(
        SQLiteExternalActionOperationRepository, "claim_execution", conflict
    )
    status, _, payload = _request(_app(path), body=_body())
    assert status == "409 Conflict"
    assert payload == {"error": "approval_conflict"}
    assert _counts(path) == (0, 0)


def test_candidate_decision_retries_only_a_definite_no_effect_with_the_same_key(tmp_path):
    path = tmp_path / "no-effect.sqlite"
    _seed(path)

    def plan(_operation_id, attempt):
        return (
            SandboxCalendarOutcome.NO_EFFECT
            if attempt == 1
            else SandboxCalendarOutcome.SUCCESS
        )

    app = _app(path, plan)
    body = _body()
    status, _, payload = _request(app, body=body)
    assert status == "502 Bad Gateway"
    assert payload == {"error": "calendar_action_failed"}
    assert _counts(path) == (1, 0)

    retry_status, _, retry = _request(app, body=body)
    assert retry_status == "200 OK"
    assert retry == {"schema_version": 1, "outcome": "completed"}
    assert _counts(path) == (2, 1)


def test_candidate_decision_delegates_existing_candidate_routes(tmp_path):
    path = tmp_path / "delegate.sqlite"
    _seed(path)
    status, _, payload = _request(
        _app(path), method="GET", path="/v1/candidate/schedule-event"
    )
    assert status == "404 Not Found"
    assert payload == {"error": "delegated"}


def test_candidate_decision_openapi_is_strict_and_version_bound():
    document = candidate_approval_openapi_document()
    assert CandidateScheduleActionWSGIApp.PATH in document["paths"]
    path = candidate_schedule_action_openapi_paths()[CandidateScheduleActionWSGIApp.PATH]["post"]
    schema = path["requestBody"]["content"]["application/json"]["schema"]
    assert path["security"] == [{"bearerAuth": []}]
    assert schema["additionalProperties"] is False
    assert schema["required"] == [
        "schema_version", "event_id", "state_version", "decision", "confirm"
    ]
    assert schema["properties"]["confirm"] == {"const": True}
    assert schema["properties"]["state_version"]["maximum"] == (1 << 63) - 1
    assert path["responses"]["202"]["description"].startswith("Provider outcome is ambiguous")
    assert path["responses"]["409"]["content"]["application/json"]["schema"]["properties"]["error"]["const"] == "approval_conflict"


def test_runtime_candidate_app_composes_the_candidate_decision_route(tmp_path):
    from career_agent_ai.application.runtime.composition import RuntimeCandidateApp

    path = tmp_path / "runtime.sqlite"
    _seed(path)
    runtime = RuntimeCandidateApp(
        database_path=str(path),
        jobs=(),
        resolve_bearer=TOKENS.get,
    )
    try:
        status, _, payload = _request(runtime, body=_body("decline"))
        assert status == "200 OK"
        assert payload == {"schema_version": 1, "outcome": "completed"}
        assert _stored_event(path)[0] == "declined"
        assert _counts(path) == (1, 1)
    finally:
        runtime.close()
