from __future__ import annotations

from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
import sqlite3
from threading import Thread
from wsgiref.simple_server import WSGIRequestHandler, make_server

import pytest

from career_agent_ai.application.api.candidate_approval_api import (
    CandidateApprovalWSGIApp,
    candidate_approval_openapi_document,
)
from career_agent_ai.application.external_actions.external_action_operation import (
    ExternalActionOperation,
    ExternalActionStatus,
)
from career_agent_ai.application.runtime.composition import RuntimeCandidateApp
from career_agent_ai.application.scheduling.models import (
    ScheduleEvent,
    ScheduleEventType,
    ScheduleStatus,
)
from career_agent_ai.application.scheduling.scheduling_repository import (
    ScheduleActionCursorStaleError,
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
    source_offset_days: int = 2,
):
    database = SQLiteDatabase(str(path))
    scheduling = SQLiteSchedulingRepository(database)
    event = ScheduleEvent(
        event_id=event_id,
        candidate_id=owner,
        employer_name="Sandbox Logistics",
        event_type=ScheduleEventType.INTERVIEW,
        location="Karlsruhe",
        start_at=_NOW + timedelta(days=source_offset_days),
        end_at=_NOW + timedelta(days=source_offset_days, hours=1),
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
):
    statuses = []
    headers_seen = []

    def start_response(status, headers):
        statuses.append(status)
        headers_seen.extend(headers)

    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "QUERY_STRING": query,
        "HTTP_AUTHORIZATION": f"Bearer {token}" if token else "",
        "CONTENT_LENGTH": "0",
        "wsgi.input": BytesIO(b""),
    }
    body = b"".join(app(environ, start_response))
    return statuses[0], headers_seen, json.loads(body)


class _Loop:
    def __init__(self):
        self.calls = []

    def list_schedule_actions(self, **kwargs):
        self.calls.append(kwargs)
        return {"schema_version": 1, "revision": "0", "items": [], "next_after": None}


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
        _seed_action(
            path,
            event_id=identifier,
            source_offset_days=2 + 3 * index,
            target_offset_days=100 + 3 * index,
        )
    baseline = path.read_bytes()

    first = SQLiteCandidateScheduleActions(str(path)).list_page(
        user_id="candidate-1", limit=2
    )
    assert [item["event"]["event_id"] for item in first["items"]] == [
        "event-a", "event-b"
    ]
    assert first["next_after"] == "event-b"
    assert first["revision"].isdigit()

    with RuntimeCandidateApp(
        database_path=str(path), jobs=(), resolve_bearer=lambda _: None
    ) as runtime:
        second = runtime.list_schedule_actions(
            user_id="candidate-1", limit=2, after=first["next_after"],
            revision=first["revision"],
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
    status, headers, body = _request(app, query="limit=7&after=event-1&revision=0")
    assert status == "200 OK"
    assert ("Cache-Control", "no-store") in headers
    assert body == {"schema_version": 1, "revision": "0", "items": [], "next_after": None}
    assert loop.calls == [{
        "user_id": "candidate-1", "limit": 7, "after": "event-1", "revision": "0"
    }]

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
    "after=event-1", "revision=0", "after=event-1&revision=00",
    "after=event-1&revision=9223372036854775808",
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
    assert {item["name"] for item in operation["parameters"]} == {"limit", "after", "revision"}
    schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == {"schema_version", "revision", "items", "next_after"}
    assert "409" in operation["responses"]
    item = schema["properties"]["items"]["items"]
    assert item["additionalProperties"] is False
    assert set(item["required"]) == {
        "action_kind", "operation_status", "source_state_version", "event", "target"
    }
    serialized = json.dumps(item)
    for private_name in (
        "operation_id", "provider_event_id", "application_id", "candidate_id"
    ):
        assert private_name not in serialized


def test_schedule_action_revision_invalidates_cursor_after_operation_status_change(tmp_path):
    path = tmp_path / "revision.sqlite"
    for index, identifier in enumerate(("event-a", "event-b", "event-c")):
        _seed_action(
            path,
            event_id=identifier,
            source_offset_days=2 + 3 * index,
            target_offset_days=100 + 3 * index,
        )
    projection = SQLiteCandidateScheduleActions(str(path))
    first = projection.list_page(user_id="candidate-1", limit=1)
    assert first["next_after"] == "event-a"
    old_revision = first["revision"]

    database = SQLiteDatabase(str(path))
    database.connection.execute(
        "UPDATE external_action_operations SET status = ? WHERE operation_id = ?",
        (ExternalActionStatus.RECONCILIATION_REQUIRED.value, "private-operation-event-b"),
    )
    database.connection.commit()
    database.close()

    with pytest.raises(ScheduleActionCursorStaleError):
        projection.list_page(
            user_id="candidate-1", limit=1,
            after=first["next_after"], revision=old_revision,
        )
    refreshed = projection.list_page(user_id="candidate-1", limit=1)
    assert refreshed["revision"] != old_revision


def test_schedule_action_revision_overflow_aborts_visible_operation_transition(tmp_path):
    path = tmp_path / "revision-overflow.sqlite"
    _seed_action(path, event_id="event-overflow")
    database = SQLiteDatabase(str(path))
    database.connection.execute(
        "UPDATE candidate_schedule_action_revisions SET revision = ? WHERE candidate_id = ?",
        ((1 << 63) - 1, "candidate-1"),
    )
    database.connection.commit()

    with pytest.raises(sqlite3.IntegrityError):
        database.connection.execute(
            "UPDATE external_action_operations SET status = ? WHERE operation_id = ?",
            (ExternalActionStatus.RECONCILIATION_REQUIRED.value, "private-operation-event-overflow"),
        )
    database.connection.rollback()
    status = database.connection.execute(
        "SELECT status FROM external_action_operations WHERE operation_id = ?",
        ("private-operation-event-overflow",),
    ).fetchone()[0]
    revision = database.connection.execute(
        "SELECT revision FROM candidate_schedule_action_revisions WHERE candidate_id = ?",
        ("candidate-1",),
    ).fetchone()[0]
    assert status == ExternalActionStatus.IN_PROGRESS.value
    assert revision == (1 << 63) - 1
    database.close()


@pytest.mark.parametrize(
    "options",
    [
        {"after": "event-1"},
        {"revision": "0"},
        {"after": "event-1", "revision": "00"},
        {"after": "event-1", "revision": "9223372036854775808"},
    ],
)
def test_schedule_action_revision_pair_validation_precedes_missing_storage(tmp_path, options):
    path = tmp_path / "missing-revision.sqlite"
    with pytest.raises(ValueError):
        SQLiteCandidateScheduleActions(str(path)).list_page(
            user_id="candidate-1", **options
        )
    assert not path.exists()


def test_legacy_schedule_action_revision_backfill_is_writable_only(tmp_path):
    path = tmp_path / "legacy-revision.sqlite"
    _seed_action(path, event_id="legacy-event")
    database = SQLiteDatabase(str(path))
    trigger_names = [
        row[0]
        for row in database.connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger' "
            "AND name LIKE 'trg_candidate_schedule_action_revision_%'"
        ).fetchall()
    ]
    for name in trigger_names:
        database.connection.execute(f'DROP TRIGGER "{name}"')
    database.connection.execute("DROP TABLE candidate_schedule_action_revisions")
    database.connection.commit()
    database.close()

    before = path.read_bytes()
    with pytest.raises(sqlite3.OperationalError):
        SQLiteCandidateScheduleActions(str(path)).list_page(user_id="candidate-1")
    assert path.read_bytes() == before

    database = SQLiteDatabase(str(path))
    SQLiteExternalActionOperationRepository(database)
    SQLiteSchedulingRepository(database)
    database.close()
    page = SQLiteCandidateScheduleActions(str(path)).list_page(user_id="candidate-1")
    assert page["revision"] == "1"
    assert [item["event"]["event_id"] for item in page["items"]] == ["legacy-event"]


class _StaleLoop(_Loop):
    def list_schedule_actions(self, **kwargs):
        self.calls.append(kwargs)
        raise ScheduleActionCursorStaleError("stale")


def test_schedule_action_http_maps_stale_revision_to_conflict():
    loop = _StaleLoop()
    status, _, body = _request(
        _wsgi(loop), query="after=event-1&revision=1"
    )
    assert status == "409 Conflict"
    assert body == {"error": "schedule_action_cursor_stale"}
    assert loop.calls == [{
        "user_id": "candidate-1", "limit": 25,
        "after": "event-1", "revision": "1",
    }]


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
            page.locator("#schedule-actions-state").filter(has_text="1 active action").wait_for()
            rows = page.locator("#owned-schedule-actions").text_content() or ""
            assert "Sandbox Logistics" in rows
            assert "reconciliation_required" in rows
            action_button = page.locator("#owned-schedule-actions button")
            assert "owned-event" in action_button.get_attribute("aria-label")
            action_button.click()
            page.locator("#schedule-action-detail").filter(has_text="owned-event").wait_for()
            detail = page.locator("#schedule-action-detail").text_content() or ""
            assert '"event_id": "owned-event"' in detail
            assert '"action_kind": "reschedule"' in detail
            assert '"source_state_version": 1' in detail
            assert '"recovery_boundary": "read_only_discovery_only"' in detail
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



def test_candidate_schedule_action_dashboard_reloads_after_concurrent_revision_change(tmp_path):
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    database_path = tmp_path / "candidate-schedule-revision-ui.sqlite"
    for index in range(26):
        _seed_action(
            database_path,
            event_id=f"event-{index:02d}",
            source_offset_days=2 + 3 * index,
            target_offset_days=100 + 3 * index,
        )
    runtime = RuntimeCandidateApp(
        database_path=str(database_path),
        jobs=(),
        resolve_bearer=lambda token: "candidate-1" if token == "candidate-token" else None,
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
            page.locator("#token").fill("candidate-token")
            page.locator("#list-schedule-actions").click()
            page.locator("#schedule-actions-state").filter(has_text="25 active actions").wait_for()
            assert page.locator("#next-schedule-actions").is_enabled()

            database = SQLiteDatabase(str(database_path))
            database.connection.execute(
                "UPDATE external_action_operations SET status = ? WHERE operation_id = ?",
                (
                    ExternalActionStatus.RECONCILIATION_REQUIRED.value,
                    "private-operation-event-00",
                ),
            )
            database.connection.commit()
            database.close()

            page.locator("#next-schedule-actions").click()
            page.locator("#schedule-actions-state").filter(has_text="Pending actions changed").wait_for()
            assert page.locator("#owned-schedule-actions").text_content() == ""
            assert page.locator("#next-schedule-actions").is_disabled()

            page.locator("#list-schedule-actions").click()
            page.locator("#schedule-actions-state").filter(has_text="25 active actions").wait_for()
            buttons = page.locator("#owned-schedule-actions button")
            assert "event-00" in (buttons.first.get_attribute("aria-label") or "")
            rows = page.locator("#owned-schedule-actions").text_content() or ""
            assert "reconciliation_required" in rows
            assert not page_errors, "; ".join(page_errors)
            browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()
        runtime.close()
