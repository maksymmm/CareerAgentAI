from __future__ import annotations

from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
import multiprocessing
import os
import sqlite3
from threading import Thread
from wsgiref.simple_server import WSGIRequestHandler, make_server

import pytest

from career_agent_ai.application.api.candidate_approval_api import (
    CandidateApprovalWSGIApp,
    candidate_approval_openapi_document,
)
from career_agent_ai.application.external_actions import ExternalActionService
from career_agent_ai.application.external_actions.external_action_operation import (
    ExternalActionOperation,
    ExternalActionStatus,
)
from career_agent_ai.application.scheduling.calendar_adapter import (
    CalendarReconciliationEvidenceError,
)
from career_agent_ai.application.scheduling.scheduling_repository import (
    SchedulingOperationConflict,
)
from career_agent_ai.application.scheduling.scheduling_service import SchedulingService
from career_agent_ai.application.scheduling.calendar_action_fingerprint import (
    calendar_action_fingerprint,
)
from career_agent_ai.application.runtime.composition import RuntimeCandidateApp
from career_agent_ai.application.scheduling.models import (
    ScheduleEvent,
    ScheduleEventType,
    ScheduleStatus,
)
from career_agent_ai.application.storage.sqlite_candidate_schedule_actions import (
    SQLiteCandidateScheduleActions,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_external_action_repository import (
    SQLiteExternalActionOperationRepository,
)
from career_agent_ai.application.storage.sqlite_scheduling_repository import (
    SQLiteSchedulingRepository,
)
from career_agent_ai.application.storage.sqlite_sandbox_calendar_provider import (
    SQLiteSandboxCalendarProvider,
    SandboxCalendarOutcome,
)

_NOW = datetime(2026, 11, 29, 9, 0, tzinfo=timezone.utc)


def _seed_action(
    path,
    *,
    owner: str = "candidate-1",
    event_id: str = "event-1",
    action_type: str = "calendar.reschedule",
    operation_status: ExternalActionStatus = ExternalActionStatus.IN_PROGRESS,
    event_status: ScheduleStatus = ScheduleStatus.ACCEPTED,
    target_offset_days: int = 5,
):
    database = SQLiteDatabase(str(path))
    scheduling = SQLiteSchedulingRepository(database)
    event = ScheduleEvent(
        event_id=event_id,
        candidate_id=owner,
        employer_name="Sandbox Logistics",
        event_type=ScheduleEventType.INTERVIEW,
        location="Karlsruhe",
        start_at=_NOW + timedelta(days=2),
        end_at=_NOW + timedelta(days=2, hours=1),
        timezone_name="Europe/Berlin",
        status=event_status,
        provider_event_id=f"private-provider-{event_id}",
        application_id=f"private-application-{event_id}",
        created_at=_NOW,
        updated_at=_NOW,
    )
    scheduling.create(event)
    payload = {
        "event_id": event.event_id,
        "event_version": event.version,
        "event_start_at": event.start_at.isoformat(),
        "event_end_at": event.end_at.isoformat() if event.end_at else None,
        "event_timezone_name": event.timezone_name,
        "event_status": event.status.value,
    }
    target_start = None
    target_end = None
    if action_type == "calendar.reschedule":
        target_start = _NOW + timedelta(days=target_offset_days)
        target_end = target_start + timedelta(hours=1)
        payload.update({
            "start_at": target_start.isoformat(),
            "end_at": target_end.isoformat(),
            "timezone_name": "Europe/Berlin",
        })
    operation_id = f"private-operation-{event_id}"
    operations = SQLiteExternalActionOperationRepository(database)
    operations.create(ExternalActionOperation(
        operation_id=operation_id,
        action_type=action_type,
        payload=payload,
    ))
    allowed = (
        (ScheduleStatus.PROPOSED, ScheduleStatus.RESCHEDULE_REQUESTED)
        if action_type in {"calendar.accept", "calendar.decline"}
        else (
            ScheduleStatus.PROPOSED,
            ScheduleStatus.ACCEPTED,
            ScheduleStatus.RESCHEDULE_REQUESTED,
        )
    )
    scheduling.claim_action(
        event_id,
        operation_id,
        allowed,
        expected_version=event.version,
        reservation_start=target_start,
        reservation_end=target_end,
        enforce_conflicts=action_type == "calendar.reschedule",
    )
    if operation_status != ExternalActionStatus.PREPARED:
        database.connection.execute(
            "UPDATE external_action_operations SET status = ? WHERE operation_id = ?",
            (operation_status.value, operation_id),
        )
        database.connection.commit()
    database.close()
    return operation_id, payload


def _request(
    app,
    *,
    method: str = "GET",
    path: str = "/v1/candidate/schedule-actions",
    query: str = "",
    token: str | None = "valid",
    body: dict | None = None,
    content_type: str = "application/json",
):
    statuses = []
    headers_seen = []

    def start_response(status, headers):
        statuses.append(status)
        headers_seen.extend(headers)

    encoded_body = b"" if body is None else json.dumps(body).encode("utf-8")
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "QUERY_STRING": query,
        "HTTP_AUTHORIZATION": f"Bearer {token}" if token else "",
        "CONTENT_TYPE": content_type,
        "CONTENT_LENGTH": str(len(encoded_body)),
        "wsgi.input": BytesIO(encoded_body),
    }
    body = b"".join(app(environ, start_response))
    return statuses[0], headers_seen, json.loads(body)


class _Loop:
    def __init__(self):
        self.calls = []
        self.reconciliation_calls = []

    def list_schedule_actions(self, **kwargs):
        self.calls.append(kwargs)
        return {"schema_version": 1, "items": [], "next_after": None}

    def resolve_schedule_action_reconciliation(self, event_id, **kwargs):
        self.reconciliation_calls.append({"event_id": event_id, **kwargs})
        return {
            "schema_version": 1,
            "action_kind": kwargs["action_kind"],
            "operation_status": "succeeded",
            "event": {"event_id": event_id, "state_version": kwargs["source_state_version"] + 1},
        }


def _wsgi(loop):
    return CandidateApprovalWSGIApp(
        loop,
        resolve_bearer=lambda token: "candidate-1" if token == "valid" else None,
    )


def test_schedule_action_projection_discovers_only_owned_active_actions_and_redacts_ids(tmp_path):
    path = tmp_path / "actions.sqlite"
    _seed_action(path, event_id="a-accept", action_type="calendar.accept",
                 operation_status=ExternalActionStatus.IN_PROGRESS,
                 event_status=ScheduleStatus.PROPOSED)
    _seed_action(path, event_id="b-decline", action_type="calendar.decline",
                 operation_status=ExternalActionStatus.RECONCILIATION_REQUIRED,
                 event_status=ScheduleStatus.PROPOSED)
    _seed_action(path, event_id="c-reschedule", action_type="calendar.reschedule",
                 operation_status=ExternalActionStatus.IN_PROGRESS,
                 event_status=ScheduleStatus.ACCEPTED)
    _seed_action(path, owner="other-candidate", event_id="foreign",
                 action_type="calendar.reschedule")

    baseline = path.read_bytes()
    projection = SQLiteCandidateScheduleActions(str(path))
    first = projection.list_page(user_id="candidate-1", limit=3)
    second = projection.list_page(user_id="candidate-1", limit=3)
    assert first == second
    assert [item["event"]["event_id"] for item in first["items"]] == [
        "a-accept", "b-decline", "c-reschedule"
    ]
    assert [item["action_kind"] for item in first["items"]] == [
        "accept", "decline", "reschedule"
    ]
    assert [item["operation_status"] for item in first["items"]] == [
        "in_progress", "reconciliation_required", "in_progress"
    ]
    assert first["items"][2]["target"] == {
        "start_at": (_NOW + timedelta(days=5)).isoformat(),
        "end_at": (_NOW + timedelta(days=5, hours=1)).isoformat(),
        "timezone_name": "Europe/Berlin",
    }
    assert all(
        len(item["action_fingerprint"]) == 64
        and all(character in "0123456789abcdef" for character in item["action_fingerprint"])
        for item in first["items"]
    )
    assert first["next_after"] is None
    serialized = json.dumps(first)
    assert "private-operation" not in serialized
    assert "private-provider" not in serialized
    assert "private-application" not in serialized
    assert "candidate_id" not in serialized
    assert path.read_bytes() == baseline


def test_schedule_action_projection_keyset_pages_and_runtime_restart(tmp_path):
    path = tmp_path / "pages.sqlite"
    for index, identifier in enumerate(("event-a", "event-b", "event-c")):
        _seed_action(path, event_id=identifier, target_offset_days=5 + index)
    baseline = path.read_bytes()

    first = SQLiteCandidateScheduleActions(str(path)).list_page(
        user_id="candidate-1", limit=2
    )
    assert [item["event"]["event_id"] for item in first["items"]] == [
        "event-a", "event-b"
    ]
    assert first["next_after"] == "event-b"

    with RuntimeCandidateApp(
        database_path=str(path), jobs=(), resolve_bearer=lambda _: None
    ) as runtime:
        second = runtime.list_schedule_actions(
            user_id="candidate-1", limit=2, after=first["next_after"]
        )
        assert [item["event"]["event_id"] for item in second["items"]] == ["event-c"]
        assert second["next_after"] is None
    with pytest.raises(RuntimeError, match="closed"):
        runtime.list_schedule_actions(user_id="candidate-1")
    assert path.read_bytes() == baseline


def test_foreign_corrupt_operation_is_not_parsed_for_owner_projection(tmp_path):
    path = tmp_path / "foreign.sqlite"
    _seed_action(path, event_id="owned")
    foreign_operation, _ = _seed_action(
        path, owner="other-candidate", event_id="foreign"
    )
    database = SQLiteDatabase(str(path))
    database.connection.execute(
        "UPDATE external_action_operations SET payload_json = ? WHERE operation_id = ?",
        ("{not-json", foreign_operation),
    )
    database.connection.commit()
    database.close()
    baseline = path.read_bytes()

    result = SQLiteCandidateScheduleActions(str(path)).list_page(user_id="candidate-1")
    assert [item["event"]["event_id"] for item in result["items"]] == ["owned"]
    assert path.read_bytes() == baseline


@pytest.mark.parametrize("mutation", [
    "UPDATE external_action_operations SET payload_json = '{\"event_id\":\"x\",\"event_id\":\"y\"}'",
    "UPDATE external_action_operations SET payload_json = '{\"event_id\":\"event-1\",\"event_version\":2}'",
    "UPDATE external_action_operations SET status = 'succeeded'",
    "UPDATE external_action_operations SET status = 'prepared'",
])
def test_corrupt_or_terminal_active_action_fails_closed(tmp_path, mutation):
    path = tmp_path / "corrupt.sqlite"
    _seed_action(path, event_id="event-1")
    database = SQLiteDatabase(str(path))
    database.connection.execute(mutation)
    database.connection.commit()
    database.close()
    baseline = path.read_bytes()

    with pytest.raises(ValueError, match="Persisted candidate schedule action is malformed"):
        SQLiteCandidateScheduleActions(str(path)).list_page(user_id="candidate-1")
    assert path.read_bytes() == baseline



def test_missing_active_operation_fails_closed(tmp_path):
    path = tmp_path / "missing-operation.sqlite"
    _seed_action(path, event_id="event-1")
    database = SQLiteDatabase(str(path))
    database.connection.execute(
        "UPDATE scheduling_events SET active_action_operation_id = 'missing-operation' "
        "WHERE event_id = 'event-1'"
    )
    database.connection.commit()
    database.close()
    with pytest.raises(ValueError, match="Persisted candidate schedule action is malformed"):
        SQLiteCandidateScheduleActions(str(path)).list_page(user_id="candidate-1")


def test_reschedule_target_tampering_fails_closed(tmp_path):
    path = tmp_path / "target.sqlite"
    operation_id, payload = _seed_action(path, event_id="event-1")
    payload["start_at"] = "not-a-date"
    database = SQLiteDatabase(str(path))
    database.connection.execute(
        "UPDATE external_action_operations SET payload_json = ? WHERE operation_id = ?",
        (json.dumps(payload), operation_id),
    )
    database.connection.commit()
    database.close()

    with pytest.raises(ValueError, match="Persisted candidate schedule action is malformed"):
        SQLiteCandidateScheduleActions(str(path)).list_page(user_id="candidate-1")


@pytest.mark.parametrize("options", [
    {"user_id": ""}, {"user_id": "bad/owner"}, {"limit": 0}, {"limit": 101},
    {"limit": True}, {"limit": 1.0}, {"after": ""}, {"after": " padded"},
    {"after": "bad/cursor"}, {"after": "x" * 201},
])
def test_schedule_action_validation_precedes_missing_storage(tmp_path, options):
    path = tmp_path / "missing.sqlite"
    with pytest.raises(ValueError):
        SQLiteCandidateScheduleActions(str(path)).list_page(
            **({"user_id": "candidate-1"} | options)
        )
    assert not path.exists()


def test_schedule_action_read_does_not_create_missing_storage(tmp_path):
    path = tmp_path / "missing.sqlite"
    with pytest.raises(sqlite3.OperationalError):
        SQLiteCandidateScheduleActions(str(path)).list_page(user_id="candidate-1")
    assert not path.exists()


def test_schedule_action_query_uses_owner_active_action_index(tmp_path):
    path = tmp_path / "index.sqlite"
    database = SQLiteDatabase(str(path))
    SQLiteSchedulingRepository(database)
    plan = database.connection.execute(
        """
        EXPLAIN QUERY PLAN
        SELECT event_id
        FROM scheduling_events
        WHERE candidate_id = ? AND event_id > ?
          AND active_action_operation_id IS NOT NULL
        ORDER BY event_id LIMIT ?
        """,
        ("candidate-1", "", 26),
    ).fetchall()
    assert "SEARCH" in str(plan)
    assert "idx_scheduling_candidate_active_action" in str(plan)
    assert "TEMP B-TREE" not in str(plan)
    database.close()


def test_schedule_action_http_route_is_authenticated_bounded_and_get_only():
    loop = _Loop()
    app = _wsgi(loop)
    status, headers, body = _request(app, query="limit=7&after=event-1")
    assert status == "200 OK"
    assert ("Cache-Control", "no-store") in headers
    assert body == {"schema_version": 1, "items": [], "next_after": None}
    assert loop.calls == [{"user_id": "candidate-1", "limit": 7, "after": "event-1"}]

    status, _, body = _request(app, token=None)
    assert status == "401 Unauthorized"
    assert body == {"error": "unauthorized"}
    assert len(loop.calls) == 1

    status, headers, body = _request(app, method="POST")
    assert status == "405 Method Not Allowed"
    assert ("Allow", "GET") in headers
    assert body == {"error": "method_not_allowed"}


@pytest.mark.parametrize("query", [
    "limit=0", "limit=101", "limit=1.5", "limit=01&limit=2",
    "after=bad%2Fcursor", "unknown=value", "after=%ZZ",
])
def test_schedule_action_http_rejects_invalid_query_before_projection(query):
    loop = _Loop()
    status, _, body = _request(_wsgi(loop), query=query)
    assert status == "400 Bad Request"
    assert body == {"error": "invalid_request"}
    assert loop.calls == []


def test_schedule_action_openapi_is_explicit_and_contains_no_private_identifiers():
    operation = candidate_approval_openapi_document()["paths"][
        "/v1/candidate/schedule-actions"
    ]["get"]
    assert operation["security"] == [{"bearerAuth": []}]
    assert {item["name"] for item in operation["parameters"]} == {"limit", "after"}
    schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
    assert schema["additionalProperties"] is False
    item = schema["properties"]["items"]["items"]
    assert item["additionalProperties"] is False
    assert set(item["required"]) == {
        "action_kind", "operation_status", "source_state_version",
        "action_fingerprint", "event", "target"
    }
    serialized = json.dumps(item)
    for private_name in (
        "operation_id", "provider_event_id", "application_id", "candidate_id"
    ):
        assert private_name not in serialized


class _QuietScheduleUIHandler(WSGIRequestHandler):
    def log_message(self, format, *args):
        return


def test_candidate_dashboard_discovers_owned_schedule_actions_without_provider_or_calendar_mutation(tmp_path):
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    database_path = tmp_path / "candidate-schedule-ui.sqlite"
    _seed_action(
        database_path,
        owner="candidate-1",
        event_id="owned-event",
        action_type="calendar.reschedule",
        operation_status=ExternalActionStatus.RECONCILIATION_REQUIRED,
        event_status=ScheduleStatus.ACCEPTED,
        target_offset_days=8,
    )
    _seed_action(
        database_path,
        owner="candidate-2",
        event_id="foreign-event",
        action_type="calendar.accept",
        operation_status=ExternalActionStatus.IN_PROGRESS,
        event_status=ScheduleStatus.PROPOSED,
    )
    baseline = database_path.read_bytes()
    runtime = RuntimeCandidateApp(
        database_path=str(database_path),
        jobs=(),
        resolve_bearer=lambda token: {
            "candidate-token": "candidate-1",
            "other-token": "candidate-2",
        }.get(token),
    )
    server = make_server("127.0.0.1", 0, runtime, handler_class=_QuietScheduleUIHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page()
            page_errors = []
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/sandbox/candidate")
            assert not page_errors, "; ".join(page_errors)
            page.locator("#token").fill("candidate-token")
            page.locator("#list-schedule-actions").click()
            page.wait_for_function(
                "document.getElementById('schedule-actions-state').textContent.includes('1 active action')"
            )
            rows = page.locator("#owned-schedule-actions").text_content() or ""
            assert "Sandbox Logistics" in rows
            assert "reconciliation_required" in rows
            action_button = page.locator("#owned-schedule-actions button")
            assert "owned-event" in action_button.get_attribute("aria-label")
            action_button.click()
            page.wait_for_function(
                "document.getElementById('schedule-action-detail').textContent.includes('owned-event')"
            )
            detail = page.locator("#schedule-action-detail").text_content() or ""
            assert '"event_id": "owned-event"' in detail
            assert '"action_kind": "reschedule"' in detail
            assert '"source_state_version": 1' in detail
            assert '"recovery_boundary": "provider_evidence_reconciliation_only"' in detail
            assert page.locator("#schedule-action-reconciliation-panel").is_visible()
            assert page.locator("#confirm-reschedule-completed").is_disabled()
            assert "private-operation" not in detail
            assert "private-provider" not in detail
            assert "private-application" not in detail
            page.locator("#token").fill("other-token")
            assert page.locator("#owned-schedule-actions").text_content() == ""
            assert page.locator("#schedule-action-detail").text_content() == ""
            assert page.locator("#next-schedule-actions").is_disabled()
            assert not page_errors, "; ".join(page_errors)
            browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()
        runtime.close()
    assert database_path.read_bytes() == baseline


def _seed_timeout_reschedule(path, *, owner: str = "candidate-1", event_id: str = "event-timeout"):
    """Create one durable reschedule whose sandbox provider timed out after its effect."""
    database = SQLiteDatabase(str(path))
    scheduling = SQLiteSchedulingRepository(database)
    operations = SQLiteExternalActionOperationRepository(database)
    provider = SQLiteSandboxCalendarProvider(
        database,
        plan=lambda _operation_id, _attempt: SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT,
    )
    service = SchedulingService(
        scheduling,
        provider,
        ExternalActionService(
            operations,
            SchedulingService.action_adapter(provider, scheduling),
        ),
        require_provider_evidence=True,
    )
    event = ScheduleEvent(
        event_id=event_id,
        candidate_id=owner,
        employer_name="Sandbox Logistics",
        event_type=ScheduleEventType.INTERVIEW,
        location="Karlsruhe",
        start_at=_NOW + timedelta(days=2),
        end_at=_NOW + timedelta(days=2, hours=1),
        timezone_name="Europe/Berlin",
        status=ScheduleStatus.ACCEPTED,
        created_at=_NOW,
        updated_at=_NOW,
    )
    scheduling.create(event)
    target_start = _NOW + timedelta(days=8)
    target_end = target_start + timedelta(hours=1)
    operation_id = f"sandbox-reschedule-{event_id}"
    service.reschedule(
        operation_id,
        event_id,
        start_at=target_start,
        end_at=target_end,
        timezone_name="Europe/Berlin",
        human_approved=True,
    )
    operation = service.get_operation(operation_id)
    assert operation is not None
    assert operation.status == ExternalActionStatus.RECONCILIATION_REQUIRED
    assert provider.effect_count(operation_id) == 1
    database.close()
    return operation_id, target_start, target_end


def _seed_timeout_simple_action(
    path, action_kind: str, *, owner: str = "candidate-1", event_id: str
):
    """Create one accepted/declined provider effect whose local terminal write is ambiguous."""
    if action_kind not in {"accept", "decline"}:
        raise ValueError("action_kind must be accept or decline.")
    database = SQLiteDatabase(str(path))
    scheduling = SQLiteSchedulingRepository(database)
    operations = SQLiteExternalActionOperationRepository(database)
    provider = SQLiteSandboxCalendarProvider(
        database,
        plan=lambda _operation_id, _attempt: SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT,
    )
    service = SchedulingService(
        scheduling,
        provider,
        ExternalActionService(
            operations,
            SchedulingService.action_adapter(provider, scheduling),
        ),
        require_provider_evidence=True,
    )
    event = ScheduleEvent(
        event_id=event_id,
        candidate_id=owner,
        employer_name="Sandbox Logistics",
        event_type=ScheduleEventType.INTERVIEW,
        location="Karlsruhe",
        start_at=_NOW + timedelta(days=2),
        end_at=_NOW + timedelta(days=2, hours=1),
        timezone_name="Europe/Berlin",
        status=ScheduleStatus.PROPOSED,
        created_at=_NOW,
        updated_at=_NOW,
    )
    scheduling.create(event)
    operation_id = f"sandbox-{action_kind}-{event_id}"
    if action_kind == "accept":
        service.accept(operation_id, event_id, human_approved=True)
    else:
        service.decline(operation_id, event_id, human_approved=True)
    operation = service.get_operation(operation_id)
    assert operation is not None
    assert operation.status == ExternalActionStatus.RECONCILIATION_REQUIRED
    assert provider.effect_count(operation_id) == 1
    database.close()
    return operation_id


def _seed_pointerless_accept(
    path, *, owner: str = "candidate-1", event_id: str = "event-pointerless-accept"
):
    """Commit one sandbox accept effect while its terminal operation write fails."""
    database = SQLiteDatabase(str(path))
    scheduling = SQLiteSchedulingRepository(database)
    operations = SQLiteExternalActionOperationRepository(database)
    provider = SQLiteSandboxCalendarProvider(database)
    service = SchedulingService(
        scheduling,
        provider,
        ExternalActionService(
            operations,
            SchedulingService.action_adapter(provider, scheduling),
        ),
        require_provider_evidence=True,
    )
    event = ScheduleEvent(
        event_id=event_id,
        candidate_id=owner,
        employer_name="Sandbox Logistics",
        event_type=ScheduleEventType.INTERVIEW,
        location="Karlsruhe",
        start_at=_NOW + timedelta(days=2),
        end_at=_NOW + timedelta(days=2, hours=1),
        timezone_name="Europe/Berlin",
        status=ScheduleStatus.PROPOSED,
        created_at=_NOW,
        updated_at=_NOW,
    )
    scheduling.create(event)
    operation_id = f"sandbox-accept-{event_id}"
    database.connection.execute(
        """
        CREATE TRIGGER fail_pointerless_accept_success
        BEFORE UPDATE OF status ON external_action_operations
        WHEN NEW.action_type = 'calendar.accept'
          AND NEW.status = 'succeeded'
        BEGIN
            SELECT RAISE(ABORT, 'simulated terminal success write failure');
        END
        """
    )
    database.connection.commit()

    assert service.accept(operation_id, event_id, human_approved=True) is None
    operation = operations.get(operation_id)
    accepted = scheduling.get(event_id)
    assert operation is not None
    assert operation.status == ExternalActionStatus.RECONCILIATION_REQUIRED
    assert accepted is not None
    assert accepted.status == ScheduleStatus.ACCEPTED
    assert accepted.version == 2
    assert accepted.provider_event_id is not None
    assert scheduling.get_active_action_operation_id(event_id, owner) is None
    assert provider.effect_count(operation_id) == 1
    attempts = database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
        (operation_id,),
    ).fetchone()[0]
    assert attempts == 1

    database.connection.execute("DROP TRIGGER fail_pointerless_accept_success")
    database.connection.commit()
    database.close()
    return operation_id


def test_pointerless_accept_recovery_is_owner_bound_and_does_not_replay(tmp_path):
    path = tmp_path / "pointerless-accept-recovery.sqlite"
    operation_id = _seed_pointerless_accept(path)
    baseline = path.read_bytes()

    page = SQLiteCandidateScheduleActions(str(path)).list_page(user_id="candidate-1")
    assert len(page["items"]) == 1
    item = page["items"][0]
    assert item["action_kind"] == "accept"
    assert item["operation_status"] == "reconciliation_required"
    assert item["source_state_version"] == 1
    assert item["event"]["state_version"] == 1
    assert item["event"]["status"] == "proposed"
    assert item["target"] == {
        "start_at": item["event"]["start_at"],
        "end_at": item["event"]["end_at"],
        "timezone_name": item["event"]["timezone_name"],
    }
    serialized = json.dumps(page)
    assert "operation_id" not in serialized
    assert "sandbox-accept-" not in serialized
    assert "provider_event_id" not in serialized
    assert path.read_bytes() == baseline

    runtime = RuntimeCandidateApp(
        database_path=str(path), jobs=(), resolve_bearer=lambda _: None
    )
    try:
        assert runtime.list_schedule_actions(user_id="another-candidate")["items"] == []
        with pytest.raises(KeyError):
            runtime.resolve_schedule_action_reconciliation(
                item["event"]["event_id"],
                user_id="another-candidate",
                action_kind="accept",
                source_state_version=item["source_state_version"],
                action_fingerprint=item["action_fingerprint"],
            )
        with pytest.raises(SchedulingOperationConflict):
            runtime.resolve_schedule_action_reconciliation(
                item["event"]["event_id"],
                user_id="candidate-1",
                action_kind="accept",
                source_state_version=item["source_state_version"] + 1,
                action_fingerprint=item["action_fingerprint"],
            )
        with pytest.raises(SchedulingOperationConflict):
            runtime.resolve_schedule_action_reconciliation(
                item["event"]["event_id"],
                user_id="candidate-1",
                action_kind="accept",
                source_state_version=item["source_state_version"],
                action_fingerprint="0" * 64,
            )
        result = runtime.resolve_schedule_action_reconciliation(
            item["event"]["event_id"],
            user_id="candidate-1",
            action_kind="accept",
            source_state_version=item["source_state_version"],
            action_fingerprint=item["action_fingerprint"],
        )
        assert result["schema_version"] == 1
        assert result["action_kind"] == "accept"
        assert result["operation_status"] == "succeeded"
        assert result["event"]["status"] == "accepted"
        assert result["event"]["state_version"] == 2
        assert "operation_id" not in result
        assert runtime.list_schedule_actions(user_id="candidate-1")["items"] == []
    finally:
        runtime.close()

    database = SQLiteDatabase(str(path))
    operation = SQLiteExternalActionOperationRepository(database).get(operation_id)
    event = SQLiteSchedulingRepository(database).get(item["event"]["event_id"])
    attempts = database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
        (operation_id,),
    ).fetchone()[0]
    effect = database.connection.execute(
        "SELECT replays FROM sandbox_calendar_effects WHERE operation_id = ?",
        (operation_id,),
    ).fetchone()
    active = database.connection.execute(
        "SELECT active_action_operation_id FROM scheduling_events WHERE event_id = ?",
        (item["event"]["event_id"],),
    ).fetchone()[0]
    assert operation.status == ExternalActionStatus.SUCCEEDED
    assert event.status == ScheduleStatus.ACCEPTED
    assert event.version == 2
    assert attempts == 1
    assert effect == (0,)
    assert active is None
    database.close()


def test_pointerless_accept_discovery_fails_closed_for_duplicate_operations(tmp_path):
    path = tmp_path / "pointerless-accept-duplicate.sqlite"
    operation_id = _seed_pointerless_accept(path)
    database = SQLiteDatabase(str(path))
    operations = SQLiteExternalActionOperationRepository(database)
    original = operations.get(operation_id)
    assert original is not None
    duplicate_id = "sandbox-accept-duplicate-event"
    operations.create(
        ExternalActionOperation(
            operation_id=duplicate_id,
            action_type="calendar.accept",
            payload=original.payload,
        )
    )
    operations.transition(
        duplicate_id,
        ExternalActionStatus.PREPARED,
        ExternalActionStatus.IN_PROGRESS,
    )
    operations.transition(
        duplicate_id,
        ExternalActionStatus.IN_PROGRESS,
        ExternalActionStatus.RECONCILIATION_REQUIRED,
        error="synthetic ambiguous duplicate",
    )
    database.close()

    with pytest.raises(ValueError, match="not uniquely bound"):
        SQLiteCandidateScheduleActions(str(path)).list_page(user_id="candidate-1")
    runtime = RuntimeCandidateApp(
        database_path=str(path), jobs=(), resolve_bearer=lambda _: None
    )
    try:
        with pytest.raises(SchedulingOperationConflict):
            runtime.resolve_schedule_action_reconciliation(
                "event-pointerless-accept",
                user_id="candidate-1",
                action_kind="accept",
                source_state_version=1,
                action_fingerprint=calendar_action_fingerprint(
                    duplicate_id, "calendar.accept", original.payload
                ),
            )
    finally:
        runtime.close()


def test_pointerless_accept_does_not_recover_in_progress_operation(tmp_path):
    path = tmp_path / "pointerless-accept-in-progress.sqlite"
    operation_id = _seed_pointerless_accept(path)
    database = SQLiteDatabase(str(path))
    database.connection.execute(
        "UPDATE external_action_operations SET status = 'in_progress' WHERE operation_id = ?",
        (operation_id,),
    )
    database.connection.commit()
    database.close()

    assert SQLiteCandidateScheduleActions(str(path)).list_page(
        user_id="candidate-1"
    )["items"] == []
    runtime = RuntimeCandidateApp(
        database_path=str(path), jobs=(), resolve_bearer=lambda _: None
    )
    try:
        with pytest.raises(SchedulingOperationConflict):
            runtime.resolve_schedule_action_reconciliation(
                "event-pointerless-accept",
                user_id="candidate-1",
                action_kind="accept",
                source_state_version=1,
                action_fingerprint="0" * 64,
            )
    finally:
        runtime.close()


def test_pointerless_accept_rechecks_event_version_before_provider_evidence(
    tmp_path, monkeypatch
):
    path = tmp_path / "pointerless-accept-version-race.sqlite"
    operation_id = _seed_pointerless_accept(path)
    runtime = RuntimeCandidateApp(
        database_path=str(path), jobs=(), resolve_bearer=lambda _: None
    )
    item = runtime.list_schedule_actions(user_id="candidate-1")["items"][0]
    original_get_event = SchedulingService.get_event
    calls = 0

    def advance_before_reconciliation_read(service, event_id):
        nonlocal calls
        calls += 1
        if calls == 2:
            connection = sqlite3.connect(path)
            try:
                connection.execute(
                    "UPDATE scheduling_events SET version = version + 1, updated_at = ? "
                    "WHERE event_id = ?",
                    (datetime.now(timezone.utc).isoformat(), event_id),
                )
                connection.commit()
            finally:
                connection.close()
        return original_get_event(service, event_id)

    monkeypatch.setattr(
        SchedulingService, "get_event", advance_before_reconciliation_read
    )
    try:
        with pytest.raises(SchedulingOperationConflict):
            runtime.resolve_schedule_action_reconciliation(
                item["event"]["event_id"],
                user_id="candidate-1",
                action_kind="accept",
                source_state_version=item["source_state_version"],
                action_fingerprint=item["action_fingerprint"],
            )
    finally:
        runtime.close()

    database = SQLiteDatabase(str(path))
    operation = SQLiteExternalActionOperationRepository(database).get(operation_id)
    attempts = database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
        (operation_id,),
    ).fetchone()[0]
    event = SQLiteSchedulingRepository(database).get(item["event"]["event_id"])
    assert calls == 2
    assert operation.status == ExternalActionStatus.RECONCILIATION_REQUIRED
    assert attempts == 1
    assert event.version == 3
    assert event.status == ScheduleStatus.ACCEPTED
    database.close()


def test_pointerless_accept_lookup_uses_partial_json_expression_indexes(tmp_path):
    path = tmp_path / "pointerless-accept-index.sqlite"
    database = SQLiteDatabase(str(path))
    SQLiteSchedulingRepository(database)
    repository = SQLiteExternalActionOperationRepository(database)
    operation_plan = database.connection.execute(
        """
        EXPLAIN QUERY PLAN
        SELECT operation_id
        FROM external_action_operations
        WHERE action_type = 'calendar.accept'
          AND status = 'reconciliation_required'
          AND json_valid(payload_json)
          AND json_extract(payload_json, '$.event_id') = ?
          AND json_extract(payload_json, '$.event_version') = ?
        LIMIT 2
        """,
        ("event-index", 1),
    ).fetchall()
    assert any(
        "idx_external_actions_accept_reconciliation_event_version" in row[3]
        for row in operation_plan
    )
    event_plan = database.connection.execute(
        """
        EXPLAIN QUERY PLAN
        SELECT event_id
        FROM scheduling_events INDEXED BY idx_scheduling_candidate_pointerless_accept
        WHERE candidate_id = ?
          AND event_id > ?
          AND active_action_operation_id IS NULL
          AND status = 'accepted'
          AND version > 1
        ORDER BY event_id
        LIMIT ?
        """,
        ("candidate-1", "", 26),
    ).fetchall()
    assert any(
        "idx_scheduling_candidate_pointerless_accept" in row[3]
        for row in event_plan
    )
    database.connection.execute(
        """
        INSERT INTO external_action_operations (
            operation_id, action_type, payload_json, status, result_json,
            error, created_at, updated_at
        ) VALUES (?, 'calendar.accept', '{malformed', 'reconciliation_required',
                  NULL, NULL, ?, ?)
        """,
        ("malformed-unrelated-accept", _NOW.isoformat(), _NOW.isoformat()),
    )
    database.connection.commit()
    assert repository.find_reconciliation_required_for_event("event-index", 1) == ()
    database.close()


@pytest.mark.parametrize(
    ("action_kind", "expected_status"),
    [
        ("accept", ScheduleStatus.ACCEPTED),
        ("decline", ScheduleStatus.DECLINED),
    ],
)
def test_candidate_accept_and_decline_reconcile_exact_sandbox_evidence_without_replay(
    tmp_path, action_kind, expected_status
):
    path = tmp_path / f"candidate-{action_kind}-reconcile.sqlite"
    event_id = f"event-{action_kind}"
    operation_id = _seed_timeout_simple_action(path, action_kind, event_id=event_id)
    runtime = RuntimeCandidateApp(
        database_path=str(path), jobs=(), resolve_bearer=lambda _: None
    )
    try:
        item = runtime.list_schedule_actions(user_id="candidate-1")["items"][0]
        assert item["action_kind"] == action_kind
        assert item["operation_status"] == "reconciliation_required"
        with pytest.raises(KeyError):
            runtime.resolve_schedule_action_reconciliation(
                event_id,
                user_id="another-candidate",
                action_kind=action_kind,
                source_state_version=item["source_state_version"],
                action_fingerprint=item["action_fingerprint"],
            )
        with pytest.raises(SchedulingOperationConflict):
            runtime.resolve_schedule_action_reconciliation(
                event_id,
                user_id="candidate-1",
                action_kind=action_kind,
                source_state_version=item["source_state_version"] + 1,
                action_fingerprint=item["action_fingerprint"],
            )
        with pytest.raises(SchedulingOperationConflict):
            runtime.resolve_schedule_action_reconciliation(
                event_id,
                user_id="candidate-1",
                action_kind=action_kind,
                source_state_version=item["source_state_version"],
                action_fingerprint="0" * 64,
            )
        result = runtime.resolve_schedule_action_reconciliation(
            event_id,
            user_id="candidate-1",
            action_kind=action_kind,
            source_state_version=item["source_state_version"],
            action_fingerprint=item["action_fingerprint"],
        )
        assert result["schema_version"] == 1
        assert result["action_kind"] == action_kind
        assert result["operation_status"] == "succeeded"
        assert result["event"]["event_id"] == event_id
        assert result["event"]["state_version"] == item["source_state_version"] + 1
        assert result["event"]["status"] == expected_status.value
        assert result["event"]["start_at"] == item["event"]["start_at"]
        assert result["event"]["end_at"] == item["event"]["end_at"]
        assert result["event"]["timezone_name"] == item["event"]["timezone_name"]
        assert "provider_event_id" not in result["event"]
        assert "application_id" not in result["event"]
        assert "candidate_id" not in result["event"]
        assert "operation_id" not in result
        assert runtime.list_schedule_actions(user_id="candidate-1")["items"] == []
    finally:
        runtime.close()

    database = SQLiteDatabase(str(path))
    effect = database.connection.execute(
        "SELECT replays FROM sandbox_calendar_effects WHERE operation_id = ?",
        (operation_id,),
    ).fetchone()
    attempts = database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
        (operation_id,),
    ).fetchone()[0]
    operation = SQLiteExternalActionOperationRepository(database).get(operation_id)
    event = SQLiteSchedulingRepository(database).get(event_id)
    active = database.connection.execute(
        "SELECT active_action_operation_id FROM scheduling_events WHERE event_id = ?",
        (event_id,),
    ).fetchone()[0]
    assert effect == (0,)
    assert attempts == 1
    assert operation.status == ExternalActionStatus.SUCCEEDED
    assert event.status == expected_status
    assert event.version == 2
    assert active is None
    database.close()


@pytest.mark.parametrize("action_kind", ["accept", "decline"])
def test_candidate_accept_and_decline_reconciliation_fail_closed_without_present_evidence(
    tmp_path, action_kind
):
    path = tmp_path / f"candidate-{action_kind}-absent.sqlite"
    event_id = f"event-{action_kind}-absent"
    operation_id, _payload = _seed_action(
        path,
        event_id=event_id,
        action_type=f"calendar.{action_kind}",
        operation_status=ExternalActionStatus.RECONCILIATION_REQUIRED,
        event_status=ScheduleStatus.PROPOSED,
    )
    runtime = RuntimeCandidateApp(
        database_path=str(path), jobs=(), resolve_bearer=lambda _: None
    )
    try:
        item = runtime.list_schedule_actions(user_id="candidate-1")["items"][0]
        with pytest.raises(CalendarReconciliationEvidenceError):
            runtime.resolve_schedule_action_reconciliation(
                event_id,
                user_id="candidate-1",
                action_kind=action_kind,
                source_state_version=item["source_state_version"],
                action_fingerprint=item["action_fingerprint"],
            )
        with pytest.raises(SchedulingOperationConflict):
            runtime.resolve_schedule_action_reconciliation(
                event_id,
                user_id="candidate-1",
                action_kind=action_kind,
                source_state_version=item["source_state_version"],
                action_fingerprint="0" * 64,
            )
    finally:
        runtime.close()

    database = SQLiteDatabase(str(path))
    event = SQLiteSchedulingRepository(database).get(event_id)
    operation = SQLiteExternalActionOperationRepository(database).get(operation_id)
    active = database.connection.execute(
        "SELECT active_action_operation_id FROM scheduling_events WHERE event_id = ?",
        (event_id,),
    ).fetchone()[0]
    assert event.status == ScheduleStatus.PROPOSED
    assert event.version == 1
    assert active == operation_id
    assert operation.status == ExternalActionStatus.RECONCILIATION_REQUIRED
    database.close()



def test_candidate_reconciliation_rejects_payload_bound_to_a_different_event_even_with_matching_fingerprint(
    tmp_path,
):
    path = tmp_path / "candidate-action-event-binding.sqlite"
    event_id = "event-tampered"
    operation_id, _payload = _seed_action(
        path,
        event_id=event_id,
        action_type="calendar.accept",
        operation_status=ExternalActionStatus.RECONCILIATION_REQUIRED,
        event_status=ScheduleStatus.PROPOSED,
    )
    database = SQLiteDatabase(str(path))
    stored = database.connection.execute(
        "SELECT payload_json FROM external_action_operations WHERE operation_id = ?",
        (operation_id,),
    ).fetchone()[0]
    tampered_payload = json.loads(stored)
    tampered_payload["event_id"] = "different-event"
    database.connection.execute(
        "UPDATE external_action_operations SET payload_json = ? WHERE operation_id = ?",
        (json.dumps(tampered_payload), operation_id),
    )
    database.connection.commit()
    fingerprint = calendar_action_fingerprint(
        operation_id, "calendar.accept", tampered_payload
    )
    database.close()

    runtime = RuntimeCandidateApp(
        database_path=str(path), jobs=(), resolve_bearer=lambda _: None
    )
    try:
        with pytest.raises(SchedulingOperationConflict):
            runtime.resolve_schedule_action_reconciliation(
                event_id,
                user_id="candidate-1",
                action_kind="accept",
                source_state_version=1,
                action_fingerprint=fingerprint,
            )
    finally:
        runtime.close()

    database = SQLiteDatabase(str(path))
    event = SQLiteSchedulingRepository(database).get(event_id)
    operation = SQLiteExternalActionOperationRepository(database).get(operation_id)
    active = database.connection.execute(
        "SELECT active_action_operation_id FROM scheduling_events WHERE event_id = ?",
        (event_id,),
    ).fetchone()[0]
    attempts = database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
        (operation_id,),
    ).fetchone()[0]
    assert event.status == ScheduleStatus.PROPOSED
    assert event.version == 1
    assert active == operation_id
    assert operation.status == ExternalActionStatus.RECONCILIATION_REQUIRED
    assert attempts == 0
    database.close()


def test_candidate_reschedule_reconciliation_is_owner_version_and_fingerprint_bound(tmp_path):
    path = tmp_path / "candidate-reschedule-reconcile.sqlite"
    operation_id, target_start, target_end = _seed_timeout_reschedule(path)
    runtime = RuntimeCandidateApp(
        database_path=str(path), jobs=(), resolve_bearer=lambda _: None
    )
    try:
        item = runtime.list_schedule_actions(user_id="candidate-1")["items"][0]
        result = runtime.resolve_schedule_action_reconciliation(
            item["event"]["event_id"],
            user_id="candidate-1",
            action_kind="reschedule",
            source_state_version=item["source_state_version"],
            action_fingerprint=item["action_fingerprint"],
        )
        assert result["schema_version"] == 1
        assert result["action_kind"] == "reschedule"
        assert result["operation_status"] == "succeeded"
        assert result["event"]["event_id"] == item["event"]["event_id"]
        assert result["event"]["state_version"] == item["source_state_version"] + 1
        assert result["event"]["status"] == "reschedule_requested"
        assert result["event"]["start_at"] == target_start.isoformat()
        assert result["event"]["end_at"] == target_end.isoformat()
        assert "provider_event_id" not in result["event"]
        assert "application_id" not in result["event"]
        assert "candidate_id" not in result["event"]
        assert "operation_id" not in result
        assert runtime.list_schedule_actions(user_id="candidate-1")["items"] == []
    finally:
        runtime.close()

    database = SQLiteDatabase(str(path))
    effect = database.connection.execute(
        "SELECT replays FROM sandbox_calendar_effects WHERE operation_id = ?",
        (operation_id,),
    ).fetchone()
    attempts = database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
        (operation_id,),
    ).fetchone()[0]
    operation = SQLiteExternalActionOperationRepository(database).get(operation_id)
    assert effect == (0,)
    assert attempts == 1
    assert operation.status == ExternalActionStatus.SUCCEEDED
    database.close()


def test_candidate_reschedule_reconciliation_fails_closed_without_present_provider_evidence(tmp_path):
    path = tmp_path / "candidate-reschedule-absent.sqlite"
    _seed_action(
        path,
        event_id="event-absent",
        action_type="calendar.reschedule",
        operation_status=ExternalActionStatus.RECONCILIATION_REQUIRED,
        event_status=ScheduleStatus.ACCEPTED,
    )
    runtime = RuntimeCandidateApp(
        database_path=str(path), jobs=(), resolve_bearer=lambda _: None
    )
    try:
        item = runtime.list_schedule_actions(user_id="candidate-1")["items"][0]
        with pytest.raises(CalendarReconciliationEvidenceError):
            runtime.resolve_schedule_action_reconciliation(
                "event-absent",
                user_id="candidate-1",
                action_kind="reschedule",
                source_state_version=item["source_state_version"],
                action_fingerprint=item["action_fingerprint"],
            )
        with pytest.raises(SchedulingOperationConflict):
            runtime.resolve_schedule_action_reconciliation(
                "event-absent",
                user_id="candidate-1",
                action_kind="reschedule",
                source_state_version=item["source_state_version"],
                action_fingerprint="0" * 64,
            )
        with pytest.raises(KeyError):
            runtime.resolve_schedule_action_reconciliation(
                "event-absent",
                user_id="other-candidate",
                action_kind="reschedule",
                source_state_version=item["source_state_version"],
                action_fingerprint=item["action_fingerprint"],
            )
    finally:
        runtime.close()

    database = SQLiteDatabase(str(path))
    event = SQLiteSchedulingRepository(database).get("event-absent")
    operation = SQLiteExternalActionOperationRepository(database).get("private-operation-event-absent")
    active = database.connection.execute(
        "SELECT active_action_operation_id FROM scheduling_events WHERE event_id = ?",
        ("event-absent",),
    ).fetchone()[0]
    assert event.status == ScheduleStatus.ACCEPTED
    assert event.version == 1
    assert operation.status == ExternalActionStatus.RECONCILIATION_REQUIRED
    assert active == "private-operation-event-absent"
    database.close()


@pytest.mark.parametrize("action_kind", ["accept", "decline", "reschedule"])
def test_schedule_action_reconciliation_http_route_is_authenticated_and_strict(action_kind):
    loop = _Loop()
    body = {
        "schema_version": 1,
        "event_id": "event-1",
        "action_kind": action_kind,
        "source_state_version": 3,
        "action_fingerprint": "a" * 64,
        "confirm_completed": True,
    }
    status, headers, result = _request(
        _wsgi(loop),
        method="POST",
        path="/v1/candidate/schedule-actions/reconcile",
        body=body,
    )
    assert status == "200 OK"
    assert ("Cache-Control", "no-store") in headers
    assert result["operation_status"] == "succeeded"
    assert result["action_kind"] == action_kind
    assert loop.reconciliation_calls == [{
        "event_id": "event-1",
        "user_id": "candidate-1",
        "action_kind": action_kind,
        "source_state_version": 3,
        "action_fingerprint": "a" * 64,
    }]

    status, headers, result = _request(
        _wsgi(loop),
        method="GET",
        path="/v1/candidate/schedule-actions/reconcile",
    )
    assert status == "405 Method Not Allowed"
    assert ("Allow", "POST") in headers
    assert result == {"error": "method_not_allowed"}

    status, _, result = _request(
        _wsgi(loop),
        method="POST",
        path="/v1/candidate/schedule-actions/reconcile",
        body=body,
        token=None,
    )
    assert status == "401 Unauthorized"
    assert result == {"error": "unauthorized"}


@pytest.mark.parametrize("body", [
    {"schema_version": 1, "event_id": "event-1", "action_kind": "reschedule",
     "source_state_version": 3, "action_fingerprint": "a" * 64, "confirm_completed": False},
    {"schema_version": 1, "event_id": "event-1", "action_kind": "unsupported",
     "source_state_version": 3, "action_fingerprint": "a" * 64, "confirm_completed": True},
    {"schema_version": 1, "event_id": "event-1", "action_kind": "reschedule",
     "source_state_version": 0, "action_fingerprint": "a" * 64, "confirm_completed": True},
    {"schema_version": 1, "event_id": "bad/event", "action_kind": "reschedule",
     "source_state_version": 3, "action_fingerprint": "a" * 64, "confirm_completed": True},
    {"schema_version": 1, "event_id": "event-1", "action_kind": "reschedule",
     "source_state_version": 3, "action_fingerprint": "A" * 64, "confirm_completed": True},
    {"schema_version": 1, "event_id": "event-1", "action_kind": "reschedule",
     "source_state_version": 3, "action_fingerprint": "a" * 64, "confirm_completed": True,
     "provider_event_id": "invented"},
])
def test_schedule_action_reconciliation_rejects_invalid_attestations(body):
    loop = _Loop()
    status, _, result = _request(
        _wsgi(loop),
        method="POST",
        path="/v1/candidate/schedule-actions/reconcile",
        body=body,
    )
    assert status == "400 Bad Request"
    assert result["error"] == "invalid_request"
    assert loop.reconciliation_calls == []


def test_schedule_action_reconciliation_openapi_is_version_bound_and_provider_verified():
    operation = candidate_approval_openapi_document()["paths"][
        "/v1/candidate/schedule-actions/reconcile"
    ]["post"]
    assert operation["security"] == [{"bearerAuth": []}]
    schema = operation["requestBody"]["content"]["application/json"]["schema"]
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == {
        "schema_version", "event_id", "action_kind", "source_state_version",
        "action_fingerprint", "confirm_completed",
    }
    assert schema["properties"]["action_kind"] == {
        "type": "string", "enum": ["accept", "decline", "reschedule"]
    }
    assert schema["properties"]["confirm_completed"] == {"const": True}
    response = operation["responses"]["200"]["content"]["application/json"]["schema"]
    assert response["additionalProperties"] is False
    assert response["properties"]["action_kind"] == {
        "type": "string", "enum": ["accept", "decline", "reschedule"]
    }
    assert "provider_event_id" not in json.dumps(response)
    assert "operation_id" not in json.dumps(response)


class _QuietReconciliationUIHandler(WSGIRequestHandler):
    def log_message(self, format, *args):
        return


def test_candidate_dashboard_reconciles_exact_reschedule_from_sandbox_evidence_without_replay(tmp_path):
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    database_path = tmp_path / "candidate-reschedule-reconcile-ui.sqlite"
    operation_id, target_start, target_end = _seed_timeout_reschedule(
        database_path, event_id="owned-reschedule"
    )
    runtime = RuntimeCandidateApp(
        database_path=str(database_path),
        jobs=(),
        resolve_bearer=lambda token: "candidate-1" if token == "candidate-token" else None,
    )
    server = make_server("127.0.0.1", 0, runtime, handler_class=_QuietReconciliationUIHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page()
            page_errors = []
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/sandbox/candidate")
            page.locator("#token").fill("candidate-token")
            page.locator("#list-schedule-actions").click()
            page.locator("#schedule-actions-state").filter(has_text="1 active action").wait_for()
            page.locator("#owned-schedule-actions button").click()
            page.locator("#schedule-action-reconciliation-panel").wait_for(state="visible")
            assert page.locator("#confirm-reschedule-completed").is_disabled()
            page.locator("#schedule-action-reconcile-confirm").check()
            assert page.locator("#confirm-reschedule-completed").is_enabled()
            page.locator("#confirm-reschedule-completed").click()
            page.locator("#schedule-actions-state").filter(has_text="Reschedule reconciled").wait_for()
            assert "no calendar action was retried" in (
                (page.locator("#schedule-actions-state").text_content() or "").casefold()
            )
            page.locator("#list-events").click()
            page.locator("#events-state").filter(has_text="1 event").wait_for()
            page.locator("#owned-events button").click()
            page.locator("#event-detail").filter(has_text="reschedule_requested").wait_for()
            detail = page.locator("#event-detail").text_content() or ""
            assert target_start.isoformat() in detail
            assert target_end.isoformat() in detail
            assert "private-provider" not in detail
            assert "private-application" not in detail
            assert not page_errors, "; ".join(page_errors)
            browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()
        runtime.close()

    database = SQLiteDatabase(str(database_path))
    effect = database.connection.execute(
        "SELECT replays FROM sandbox_calendar_effects WHERE operation_id = ?",
        (operation_id,),
    ).fetchone()
    attempt_count = database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
        (operation_id,),
    ).fetchone()[0]
    operation = SQLiteExternalActionOperationRepository(database).get(operation_id)
    assert effect == (0,)
    assert attempt_count == 1
    assert operation.status == ExternalActionStatus.SUCCEEDED
    database.close()


def test_calendar_action_fingerprint_is_stable_and_binds_operation_action_and_payload():
    payload = {
        "event_id": "event-1",
        "event_version": 4,
        "start_at": "2026-12-01T10:00:00+00:00",
    }
    fingerprint = calendar_action_fingerprint(
        "operation-1", "calendar.reschedule", payload
    )
    reordered = calendar_action_fingerprint(
        "operation-1",
        "calendar.reschedule",
        {
            "start_at": "2026-12-01T10:00:00+00:00",
            "event_version": 4,
            "event_id": "event-1",
        },
    )
    assert fingerprint == reordered
    assert len(fingerprint) == 64
    assert fingerprint != calendar_action_fingerprint(
        "operation-2", "calendar.reschedule", payload
    )
    assert fingerprint != calendar_action_fingerprint(
        "operation-1", "calendar.accept", payload
    )
    assert fingerprint != calendar_action_fingerprint(
        "operation-1", "calendar.reschedule", payload | {"event_version": 5}
    )


@pytest.mark.parametrize(
    ("operation_id", "action_type", "payload", "error"),
    [
        (None, "calendar.reschedule", {}, ValueError),
        ("", "calendar.reschedule", {}, ValueError),
        ("operation-1", None, {}, ValueError),
        ("operation-1", "", {}, ValueError),
        ("operation-1", "calendar.reschedule", [], TypeError),
        ("operation-1", "calendar.reschedule", {"value": object()}, ValueError),
        ("operation-1", "calendar.reschedule", {"value": float("nan")}, ValueError),
        ("operation-1", "calendar.reschedule", {"value": chr(0xD800)}, ValueError),
    ],
)
def test_calendar_action_fingerprint_rejects_noncanonical_inputs(
    operation_id, action_type, payload, error
):
    with pytest.raises(error):
        calendar_action_fingerprint(operation_id, action_type, payload)


def test_candidate_dashboard_reconciles_accept_and_decline_from_sandbox_evidence_without_replay(
    tmp_path,
):
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    database_path = tmp_path / "candidate-accept-decline-reconcile-ui.sqlite"
    accept_operation = _seed_timeout_simple_action(
        database_path, "accept", event_id="a-accept"
    )
    decline_operation = _seed_timeout_simple_action(
        database_path, "decline", event_id="b-decline"
    )
    runtime = RuntimeCandidateApp(
        database_path=str(database_path),
        jobs=(),
        resolve_bearer=lambda token: "candidate-1" if token == "candidate-token" else None,
    )
    server = make_server(
        "127.0.0.1", 0, runtime, handler_class=_QuietReconciliationUIHandler
    )
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page()
            page_errors = []
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/sandbox/candidate")
            page.locator("#token").fill("candidate-token")
            page.locator("#list-schedule-actions").click()
            page.locator("#owned-schedule-actions li").nth(1).wait_for()

            for action_kind, label in (("accept", "Accept"), ("decline", "Decline")):
                page.locator("#owned-schedule-actions button").first.click()
                page.locator("#schedule-action-detail").filter(
                    has_text=f'"action_kind": "{action_kind}"'
                ).wait_for()
                selected_detail = page.locator("#schedule-action-detail").text_content() or ""
                assert f'"action_kind": "{action_kind}"' in selected_detail
                assert "private-provider" not in selected_detail
                assert "private-application" not in selected_detail
                assert "operation_id" not in selected_detail
                page.locator("#schedule-action-reconciliation-panel").wait_for(state="visible")
                assert page.locator("#confirm-reschedule-completed").is_disabled()
                page.locator("#schedule-action-reconcile-confirm").check()
                assert page.locator("#confirm-reschedule-completed").is_enabled()
                page.locator("#confirm-reschedule-completed").click()
                page.locator("#schedule-actions-state").filter(
                    has_text=f"{label} reconciled"
                ).wait_for()
            assert page.locator("#owned-schedule-actions li").count() == 0
            assert not page_errors, "; ".join(page_errors)
            browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()
        runtime.close()

    database = SQLiteDatabase(str(database_path))
    for operation_id, event_id, expected_status in (
        (accept_operation, "a-accept", ScheduleStatus.ACCEPTED),
        (decline_operation, "b-decline", ScheduleStatus.DECLINED),
    ):
        effect = database.connection.execute(
            "SELECT replays FROM sandbox_calendar_effects WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
        attempts = database.connection.execute(
            "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()[0]
        operation = SQLiteExternalActionOperationRepository(database).get(operation_id)
        event = SQLiteSchedulingRepository(database).get(event_id)
        assert effect == (0,)
        assert attempts == 1
        assert operation.status == ExternalActionStatus.SUCCEEDED
        assert event.status == expected_status
    database.close()


def test_candidate_dashboard_recovers_pointerless_accept_after_terminal_write_failure(
    tmp_path,
):
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    database_path = tmp_path / "pointerless-accept-dashboard.sqlite"
    operation_id = _seed_pointerless_accept(
        database_path, event_id="event-pointerless-dashboard"
    )
    runtime = RuntimeCandidateApp(
        database_path=str(database_path),
        jobs=(),
        resolve_bearer=lambda token: (
            "candidate-1" if token == "candidate-token" else None
        ),
    )
    server = make_server(
        "127.0.0.1", 0, runtime, handler_class=_QuietReconciliationUIHandler
    )
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page()
            page_errors = []
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/sandbox/candidate")
            page.locator("#token").fill("candidate-token")
            page.locator("#list-schedule-actions").click()
            page.locator("#owned-schedule-actions li").first.wait_for()
            page.locator("#owned-schedule-actions button").first.click()
            detail = page.locator("#schedule-action-detail")
            detail.filter(has_text='"action_kind": "accept"').wait_for()
            text = detail.text_content() or ""
            assert '"state_version": 1' in text
            assert '"status": "proposed"' in text
            assert "operation_id" not in text
            assert "sandbox-accept-" not in text
            page.locator("#schedule-action-reconciliation-panel").wait_for(
                state="visible"
            )
            page.locator("#schedule-action-reconcile-confirm").check()
            page.locator("#confirm-reschedule-completed").click()
            page.locator("#schedule-actions-state").filter(
                has_text="Accept reconciled"
            ).wait_for()
            assert page.locator("#owned-schedule-actions li").count() == 0
            assert not page_errors, "; ".join(page_errors)
            browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()
        runtime.close()

    database = SQLiteDatabase(str(database_path))
    operation = SQLiteExternalActionOperationRepository(database).get(operation_id)
    event = SQLiteSchedulingRepository(database).get("event-pointerless-dashboard")
    attempts = database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
        (operation_id,),
    ).fetchone()[0]
    effect = database.connection.execute(
        "SELECT replays FROM sandbox_calendar_effects WHERE operation_id = ?",
        (operation_id,),
    ).fetchone()
    assert operation.status == ExternalActionStatus.SUCCEEDED
    assert event.status == ScheduleStatus.ACCEPTED
    assert event.version == 2
    assert attempts == 1
    assert effect == (0,)
    database.close()



def _pointerless_accept_writer_process(database_path, result_connection):
    """Create the ambiguous accept in one OS process, then exit."""
    try:
        operation_id = _seed_pointerless_accept(
            database_path, event_id="event-pointerless-cross-process"
        )
        database = SQLiteDatabase(database_path)
        try:
            operation = SQLiteExternalActionOperationRepository(database).get(operation_id)
            event = SQLiteSchedulingRepository(database).get(
                "event-pointerless-cross-process"
            )
            attempts = database.connection.execute(
                "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()[0]
            effect = database.connection.execute(
                "SELECT COUNT(*), COALESCE(MAX(replays), 0) "
                "FROM sandbox_calendar_effects WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()
            result_connection.send(
                {
                    "pid": os.getpid(),
                    "operation_status": operation.status.value,
                    "event_status": event.status.value,
                    "event_version": event.version,
                    "active_pointer": SQLiteSchedulingRepository(
                        database
                    ).get_active_action_operation_id(
                        "event-pointerless-cross-process", "candidate-1"
                    ),
                    "attempts": attempts,
                    "effects": effect[0],
                    "replays": effect[1],
                }
            )
        finally:
            database.close()
    except BaseException as exc:
        result_connection.send({"error": f"{type(exc).__name__}: {exc}"})
        raise
    finally:
        result_connection.close()


def _pointerless_accept_reconcile_process(database_path, result_connection):
    """Open a fresh runtime in another OS process and reconcile without replay."""
    try:
        runtime = RuntimeCandidateApp(
            database_path=database_path, jobs=(), resolve_bearer=lambda _: None
        )
        try:
            page = runtime.list_schedule_actions(user_id="candidate-1")
            if len(page["items"]) != 1:
                raise AssertionError(
                    f"expected one pointerless recovery item, got {len(page['items'])}"
                )
            item = page["items"][0]
            runtime.resolve_schedule_action_reconciliation(
                item["event"]["event_id"],
                user_id="candidate-1",
                action_kind="accept",
                source_state_version=item["source_state_version"],
                action_fingerprint=item["action_fingerprint"],
            )
        finally:
            runtime.close()

        database = SQLiteDatabase(database_path)
        try:
            operation = SQLiteExternalActionOperationRepository(database).get(
                "sandbox-accept-event-pointerless-cross-process"
            )
            event = SQLiteSchedulingRepository(database).get(
                "event-pointerless-cross-process"
            )
            attempts = database.connection.execute(
                "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
                (operation.operation_id,),
            ).fetchone()[0]
            effect = database.connection.execute(
                "SELECT COUNT(*), COALESCE(MAX(replays), 0) "
                "FROM sandbox_calendar_effects WHERE operation_id = ?",
                (operation.operation_id,),
            ).fetchone()
            result_connection.send(
                {
                    "pid": os.getpid(),
                    "item_count": len(page["items"]),
                    "source_state_version": item["source_state_version"],
                    "operation_status": operation.status.value,
                    "event_status": event.status.value,
                    "event_version": event.version,
                    "active_pointer": SQLiteSchedulingRepository(
                        database
                    ).get_active_action_operation_id(
                        "event-pointerless-cross-process", "candidate-1"
                    ),
                    "attempts": attempts,
                    "effects": effect[0],
                    "replays": effect[1],
                    "result_status": "succeeded",
                }
            )
        finally:
            database.close()
    except BaseException as exc:
        result_connection.send({"error": f"{type(exc).__name__}: {exc}"})
        raise
    finally:
        result_connection.close()


def _run_pointerless_accept_process(context, target, database_path):
    receive_connection, send_connection = context.Pipe(duplex=False)
    process = context.Process(
        target=target, args=(str(database_path), send_connection)
    )
    process.start()
    send_connection.close()
    try:
        if not receive_connection.poll(30):
            pytest.fail(f"{target.__name__} did not report within 30 seconds")
        result = receive_connection.recv()
    finally:
        process.join(timeout=15)
        if process.is_alive():
            process.terminate()
            process.join(timeout=5)
        receive_connection.close()
    assert process.exitcode == 0
    assert "error" not in result, result
    return result


def test_pointerless_accept_recovery_crosses_independent_os_process_restart(tmp_path):
    database_path = tmp_path / "pointerless-accept-cross-process.sqlite"
    context = multiprocessing.get_context("spawn")

    writer = _run_pointerless_accept_process(
        context, _pointerless_accept_writer_process, database_path
    )
    assert writer["operation_status"] == ExternalActionStatus.RECONCILIATION_REQUIRED.value
    assert writer["event_status"] == ScheduleStatus.ACCEPTED.value
    assert writer["event_version"] == 2
    assert writer["active_pointer"] is None
    assert writer["attempts"] == 1
    assert writer["effects"] == 1
    assert writer["replays"] == 0

    reader = _run_pointerless_accept_process(
        context, _pointerless_accept_reconcile_process, database_path
    )
    assert writer["pid"] != reader["pid"]
    assert writer["pid"] != os.getpid()
    assert reader["pid"] != os.getpid()
    assert reader["item_count"] == 1
    assert reader["source_state_version"] == 1
    assert reader["operation_status"] == ExternalActionStatus.SUCCEEDED.value
    assert reader["event_status"] == ScheduleStatus.ACCEPTED.value
    assert reader["event_version"] == 2
    assert reader["active_pointer"] is None
    assert reader["attempts"] == 1
    assert reader["effects"] == 1
    assert reader["replays"] == 0
    assert reader["result_status"] == "succeeded"
