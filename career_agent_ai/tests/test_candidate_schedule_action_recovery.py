from __future__ import annotations

from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
import sqlite3

import pytest

from career_agent_ai.application.api import candidate_approval_openapi_document
from career_agent_ai.application.external_actions import (
    ExternalActionOperation,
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
from career_agent_ai.application.storage.sqlite_candidate_schedule import SQLiteCandidateSchedule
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


def _event(event_id: str = "interview-1", owner: str = "candidate-1") -> ScheduleEvent:
    start = datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)
    return ScheduleEvent(
        event_id=event_id,
        candidate_id=owner,
        employer_name="Sandbox GmbH",
        event_type=ScheduleEventType.INTERVIEW,
        location="Sandbox video room",
        start_at=start,
        end_at=start + timedelta(hours=1),
        timezone_name="Europe/Berlin",
    )


def _stack(path, plan=None):
    database = SQLiteDatabase(str(path))
    events = SQLiteSchedulingRepository(database)
    event = _event()
    events.create(event)
    operations = SQLiteExternalActionOperationRepository(database)
    provider = SQLiteSandboxCalendarProvider(database, plan)
    external = ExternalActionService(
        operations, SchedulingService.action_adapter(provider, events)
    )
    service = SchedulingService(
        events, provider, external, require_provider_evidence=True
    )
    return database, events, operations, provider, service, event


def _request(app, *, path, method="GET", query="", token="secret"):
    captured = {}
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "QUERY_STRING": query,
        "CONTENT_LENGTH": "0",
        "CONTENT_TYPE": "application/json",
        "HTTP_AUTHORIZATION": "" if token is None else f"Bearer {token}",
        "wsgi.input": BytesIO(b""),
    }

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = headers

    body = b"".join(app(environ, start_response))
    return (captured["status"], captured["headers"]), (
        None if not body else json.loads(body)
    )


def _prepared_payload(event: ScheduleEvent) -> dict[str, object]:
    return {
        "event_id": event.event_id,
        "event_version": event.version,
        "event_start_at": event.start_at.isoformat(),
        "event_end_at": None if event.end_at is None else event.end_at.isoformat(),
        "event_timezone_name": event.timezone_name,
        "event_status": event.status.value,
    }


def test_active_ambiguous_interview_action_is_discovered_after_restart(tmp_path):
    path = tmp_path / "candidate.sqlite"
    database, events, operations, provider, service, event = _stack(
        path, lambda _key, _attempt: SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT
    )
    assert service.accept("accept:interview-1", event.event_id, human_approved=True) is None
    operation = operations.get("accept:interview-1")
    assert operation is not None
    assert operation.status == ExternalActionStatus.RECONCILIATION_REQUIRED
    assert provider.effect_count("accept:interview-1") == 1
    assert events.get(event.event_id).version == 1
    assert database.connection.execute(
        "SELECT active_action_operation_id FROM scheduling_events WHERE event_id = ?",
        (event.event_id,),
    ).fetchone()[0] == "accept:interview-1"
    database.close()

    baseline = path.read_bytes()
    result = SQLiteCandidateSchedule(str(path)).get_pending_action(
        event.event_id, user_id=event.candidate_id
    )
    assert result == {
        "schema_version": 1,
        "outcome": "pending",
        "event_id": event.event_id,
        "action": "accept",
        "operation_status": "reconciliation_required",
        "source_state_version": 1,
        "current_state_version": 1,
        "event_status": "proposed",
        "state_relation": "source",
        "target": None,
    }
    assert path.read_bytes() == baseline


def test_pointerless_provider_applied_interview_action_is_discovered(tmp_path):
    path = tmp_path / "candidate.sqlite"
    database, events, operations, provider, service, event = _stack(path)
    original_finish = operations.finish_execution
    failed = False

    def fail_terminal_success(operation_id, owner, fencing_token, status, **kwargs):
        nonlocal failed
        if status == ExternalActionStatus.SUCCEEDED and not failed:
            failed = True
            raise sqlite3.OperationalError("synthetic terminal ledger write failure")
        return original_finish(
            operation_id, owner, fencing_token, status, **kwargs
        )

    operations.finish_execution = fail_terminal_success
    assert service.accept("accept:interview-1", event.event_id, human_approved=True) is None
    operation = operations.get("accept:interview-1")
    assert operation is not None
    assert operation.status == ExternalActionStatus.RECONCILIATION_REQUIRED
    persisted = events.get(event.event_id)
    assert persisted.status == ScheduleStatus.ACCEPTED and persisted.version == 2
    assert database.connection.execute(
        "SELECT active_action_operation_id FROM scheduling_events WHERE event_id = ?",
        (event.event_id,),
    ).fetchone()[0] is None
    assert provider.effect_count("accept:interview-1") == 1
    database.close()

    result = SQLiteCandidateSchedule(str(path)).get_pending_action(
        event.event_id, user_id=event.candidate_id
    )
    assert result["outcome"] == "pending"
    assert result["operation_status"] == "reconciliation_required"
    assert result["state_relation"] == "applied"
    assert result["current_state_version"] == 2
    assert result["event_status"] == "accepted"


def test_pointerless_operation_id_rewrite_is_rejected_by_durable_fingerprint(tmp_path):
    path = tmp_path / "candidate.sqlite"
    database, events, operations, provider, service, event = _stack(path)
    original_finish = operations.finish_execution
    failed = False

    def fail_terminal_success(operation_id, owner, fencing_token, status, **kwargs):
        nonlocal failed
        if status == ExternalActionStatus.SUCCEEDED and not failed:
            failed = True
            raise sqlite3.OperationalError("synthetic terminal ledger write failure")
        return original_finish(operation_id, owner, fencing_token, status, **kwargs)

    operations.finish_execution = fail_terminal_success
    assert service.accept("accept:interview-1", event.event_id, human_approved=True) is None
    database.connection.execute(
        "UPDATE external_action_operations SET operation_id = ? WHERE operation_id = ?",
        ("accept:rewritten", "accept:interview-1"),
    )
    database.connection.commit()
    assert events.get(event.event_id).status == ScheduleStatus.ACCEPTED
    database.close()

    with pytest.raises(ValueError, match="Persisted candidate schedule action is malformed"):
        SQLiteCandidateSchedule(str(path)).get_pending_action(
            event.event_id, user_id=event.candidate_id
        )


def test_prepared_reschedule_intent_is_discovered_without_execution(tmp_path):
    path = tmp_path / "candidate.sqlite"
    database, events, operations, provider, service, event = _stack(path)
    target_start = event.start_at + timedelta(days=2)
    payload = {
        **_prepared_payload(event),
        "start_at": target_start.isoformat(),
        "end_at": (target_start + timedelta(hours=1)).isoformat(),
        "timezone_name": "Europe/Berlin",
    }
    operations.create(
        ExternalActionOperation(
            operation_id="reschedule:interview-1",
            action_type="calendar.reschedule",
            payload=payload,
        )
    )
    database.close()

    result = SQLiteCandidateSchedule(str(path)).get_pending_action(
        event.event_id, user_id=event.candidate_id
    )
    assert result["outcome"] == "pending"
    assert result["action"] == "reschedule"
    assert result["operation_status"] == "prepared"
    assert result["state_relation"] == "source"
    assert result["target"] == {
        "start_at": target_start.isoformat(),
        "end_at": (target_start + timedelta(hours=1)).isoformat(),
        "timezone_name": "Europe/Berlin",
    }


def test_no_pending_action_is_distinct_from_foreign_event(tmp_path):
    path = tmp_path / "candidate.sqlite"
    database, _events, _operations, _provider, _service, event = _stack(path)
    database.close()
    assert SQLiteCandidateSchedule(str(path)).get_pending_action(
        event.event_id, user_id=event.candidate_id
    ) == {"schema_version": 1, "outcome": "none"}
    with pytest.raises(KeyError, match="Schedule event not found"):
        SQLiteCandidateSchedule(str(path)).get_pending_action(
            event.event_id, user_id="another-candidate"
        )


def test_multiple_pending_operations_for_one_event_fail_closed(tmp_path):
    path = tmp_path / "candidate.sqlite"
    database, _events, operations, _provider, _service, event = _stack(path)
    payload = _prepared_payload(event)
    operations.create(ExternalActionOperation(
        operation_id="accept:first", action_type="calendar.accept", payload=payload
    ))
    operations.create(ExternalActionOperation(
        operation_id="decline:second", action_type="calendar.decline", payload=payload
    ))
    database.close()
    with pytest.raises(ValueError, match="Persisted candidate schedule action is malformed"):
        SQLiteCandidateSchedule(str(path)).get_pending_action(
            event.event_id, user_id=event.candidate_id
        )


def test_active_pointer_must_match_the_indexed_pending_operation(tmp_path):
    path = tmp_path / "candidate.sqlite"
    database, events, operations, _provider, _service, event = _stack(path)
    operations.create(ExternalActionOperation(
        operation_id="accept:interview-1",
        action_type="calendar.accept",
        payload=_prepared_payload(event),
    ))
    operations.transition(
        "accept:interview-1",
        ExternalActionStatus.PREPARED,
        ExternalActionStatus.IN_PROGRESS,
    )
    database.connection.execute(
        "UPDATE scheduling_events SET active_action_operation_id = ? WHERE event_id = ?",
        ("decline:other", event.event_id),
    )
    database.connection.commit()
    database.close()
    with pytest.raises(ValueError, match="Persisted candidate schedule action is malformed"):
        SQLiteCandidateSchedule(str(path)).get_pending_action(
            event.event_id, user_id=event.candidate_id
        )


@pytest.mark.parametrize(
    "corruption",
    ["missing_nullable_end", "duplicate_event_id", "source_snapshot_rewrite"],
)
def test_malformed_pending_payload_never_becomes_no_action(tmp_path, corruption):
    path = tmp_path / f"{corruption}.sqlite"
    database, _events, operations, _provider, service, event = _stack(
        path, lambda _key, _attempt: SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT
    )
    service.accept("accept:interview-1", event.event_id, human_approved=True)
    row = database.connection.execute(
        "SELECT payload_json FROM external_action_operations WHERE operation_id = ?",
        ("accept:interview-1",),
    ).fetchone()
    payload = json.loads(row[0])
    if corruption == "missing_nullable_end":
        payload.pop("event_end_at")
        encoded = json.dumps(payload)
    elif corruption == "source_snapshot_rewrite":
        payload["event_start_at"] = (
            datetime.fromisoformat(payload["event_start_at"]) + timedelta(hours=1)
        ).isoformat()
        encoded = json.dumps(payload)
    else:
        encoded = row[0].replace('"event_id":"interview-1"', '"event_id":"interview-1","event_id":"other"')
    database.connection.execute(
        "UPDATE external_action_operations SET payload_json = ? WHERE operation_id = ?",
        (encoded, "accept:interview-1"),
    )
    database.connection.commit()
    database.close()
    with pytest.raises(ValueError, match="Persisted candidate schedule action is malformed"):
        SQLiteCandidateSchedule(str(path)).get_pending_action(
            event.event_id, user_id=event.candidate_id
        )


def test_calendar_resource_identity_columns_are_immutable(tmp_path):
    path = tmp_path / "candidate.sqlite"
    database, _events, operations, _provider, _service, event = _stack(path)
    operations.create(ExternalActionOperation(
        operation_id="accept:interview-1",
        action_type="calendar.accept",
        payload=_prepared_payload(event),
    ))
    with pytest.raises(sqlite3.IntegrityError, match="external-action identity is immutable"):
        database.connection.execute(
            "UPDATE external_action_operations SET resource_id = ? WHERE operation_id = ?",
            ("other-event", "accept:interview-1"),
        )
    with pytest.raises(sqlite3.IntegrityError, match="external-action identity is immutable"):
        database.connection.execute(
            "UPDATE external_action_operations SET identity_fingerprint = ? WHERE operation_id = ?",
            ("0" * 64, "accept:interview-1"),
        )
    database.connection.rollback()
    database.close()


def test_calendar_resource_identity_migration_backfills_and_indexes_legacy_rows(tmp_path):
    path = tmp_path / "legacy.sqlite"
    database = SQLiteDatabase(str(path))
    database.connection.execute(
        """
        CREATE TABLE external_action_operations (
            operation_id TEXT PRIMARY KEY,
            action_type TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            status TEXT NOT NULL,
            result_json TEXT,
            error TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    payload = json.dumps(_prepared_payload(_event()))
    timestamp = datetime.now(timezone.utc).isoformat()
    database.connection.execute(
        "INSERT INTO external_action_operations VALUES (?, ?, ?, ?, NULL, NULL, ?, ?)",
        ("accept:interview-1", "calendar.accept", payload, "reconciliation_required", timestamp, timestamp),
    )
    database.connection.commit()
    database.close()

    database = SQLiteDatabase(str(path))
    SQLiteExternalActionOperationRepository(database)
    row = database.connection.execute(
        "SELECT resource_id, identity_fingerprint FROM external_action_operations WHERE operation_id = ?",
        ("accept:interview-1",),
    ).fetchone()
    assert row[0] == "interview-1"
    assert len(row[1]) == 64
    plan = database.connection.execute(
        "EXPLAIN QUERY PLAN SELECT operation_id FROM external_action_operations "
        "WHERE resource_id = ? AND action_type IN ('calendar.accept','calendar.decline','calendar.reschedule') "
        "AND status IN ('prepared','in_progress','reconciliation_required') ORDER BY operation_id LIMIT 2",
        ("interview-1",),
    ).fetchall()
    assert "idx_external_actions_resource_type_status" in str(plan)
    assert "TEMP B-TREE" not in str(plan)
    database.close()


def test_candidate_schedule_action_http_is_authenticated_read_only_and_documented(tmp_path):
    path = tmp_path / "candidate.sqlite"
    database, _events, _operations, _provider, service, event = _stack(
        path, lambda _key, _attempt: SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT
    )
    service.accept("accept:interview-1", event.event_id, human_approved=True)
    database.close()
    baseline = path.read_bytes()

    runtime = RuntimeCandidateApp(
        database_path=str(path),
        jobs=(),
        resolve_bearer=lambda token: {
            "secret": "candidate-1", "foreign": "candidate-2"
        }.get(token),
    )
    try:
        (status, headers), body = _request(
            runtime, path="/v1/candidate/schedule-action", query="event_id=interview-1"
        )
        assert status == "200 OK"
        assert ("Cache-Control", "no-store") in headers
        assert body["outcome"] == "pending" and body["action"] == "accept"
        assert "operation_id" not in body

        assert _request(
            runtime, path="/v1/candidate/schedule-action",
            query="event_id=interview-1&event_id=interview-1",
        )[0][0] == "400 Bad Request"
        assert _request(
            runtime, path="/v1/candidate/schedule-action", method="POST",
            query="event_id=interview-1",
        )[0][0] == "405 Method Not Allowed"
        assert _request(
            runtime, path="/v1/candidate/schedule-action",
            query="event_id=interview-1", token="bad",
        )[0][0] == "401 Unauthorized"
        assert _request(
            runtime, path="/v1/candidate/schedule-action",
            query="event_id=interview-1", token="foreign",
        )[0][0] == "404 Not Found"
    finally:
        runtime.close()

    assert path.read_bytes() == baseline
    operation = candidate_approval_openapi_document()["paths"][
        "/v1/candidate/schedule-action"
    ]["get"]
    assert operation["security"] == [{"bearerAuth": []}]
    assert {parameter["name"] for parameter in operation["parameters"]} == {"event_id"}
    schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
    assert len(schema["oneOf"]) == 2



def test_pending_action_discovery_uses_one_snapshot_during_concurrent_completion(
    tmp_path, monkeypatch
):
    path = tmp_path / "candidate.sqlite"
    database, _events, operations, provider, service, event = _stack(
        path, lambda _key, _attempt: SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT
    )
    assert service.accept(
        "accept:interview-1", event.event_id, human_approved=True
    ) is None
    pending = operations.get("accept:interview-1")
    assert pending is not None
    assert pending.status == ExternalActionStatus.RECONCILIATION_REQUIRED
    assert provider.effect_count("accept:interview-1") == 1
    database.close()

    original_open = SQLiteDatabase.open_read_only

    class BufferedCursor:
        def __init__(self, rows):
            self._rows = iter(rows)

        def fetchone(self):
            return next(self._rows, None)

    class InterleavingConnection:
        def __init__(self, connection):
            self._connection = connection
            self._interleaved = False

        @property
        def in_transaction(self):
            return self._connection.in_transaction

        def commit(self):
            return self._connection.commit()

        def rollback(self):
            return self._connection.rollback()

        def execute(self, sql, parameters=()):
            cursor = self._connection.execute(sql, parameters)
            if "FROM scheduling_events WHERE candidate_id" not in sql or self._interleaved:
                return cursor

            self._interleaved = True
            rows = cursor.fetchall()
            assert len(rows) == 1
            assert self._connection.in_transaction

            # Complete both durable rows between the event SELECT and operation
            # SELECT. The commit must be rejected while the read snapshot is held.
            writer = sqlite3.connect(path, timeout=0)
            try:
                writer.execute("BEGIN IMMEDIATE")
                event_update = writer.execute(
                    """
                    UPDATE scheduling_events
                    SET status = 'accepted',
                        version = 2,
                        active_action_operation_id = NULL
                    WHERE event_id = ? AND version = 1
                    """,
                    (event.event_id,),
                )
                operation_update = writer.execute(
                    """
                    UPDATE external_action_operations
                    SET status = 'succeeded', result_json = '{}', error = NULL
                    WHERE operation_id = ?
                      AND status = 'reconciliation_required'
                    """,
                    ("accept:interview-1",),
                )
                assert event_update.rowcount == 1
                assert operation_update.rowcount == 1
                with pytest.raises(sqlite3.OperationalError, match="locked"):
                    writer.commit()
            finally:
                writer.rollback()
                writer.close()
            return BufferedCursor(rows)

    class InterleavedDatabase:
        def __init__(self, database):
            self._database = database
            self.connection = InterleavingConnection(database.connection)

        def close(self):
            self._database.close()

    monkeypatch.setattr(
        SQLiteDatabase,
        "open_read_only",
        classmethod(lambda cls, database_path: InterleavedDatabase(
            original_open(database_path)
        )),
    )

    result = SQLiteCandidateSchedule(str(path)).get_pending_action(
        event.event_id, user_id=event.candidate_id
    )
    assert result["outcome"] == "pending"
    assert result["operation_status"] == "reconciliation_required"
    assert result["state_relation"] == "source"
    assert result["source_state_version"] == 1
    assert result["current_state_version"] == 1

    # Once discovery commits and closes its read snapshot, the same writer
    # transaction can complete normally.
    writer = sqlite3.connect(path, timeout=5)
    try:
        writer.execute("BEGIN IMMEDIATE")
        event_update = writer.execute(
            """
            UPDATE scheduling_events
            SET status = 'accepted',
                version = 2,
                active_action_operation_id = NULL
            WHERE event_id = ? AND version = 1
            """,
            (event.event_id,),
        )
        operation_update = writer.execute(
            """
            UPDATE external_action_operations
            SET status = 'succeeded', result_json = '{}', error = NULL
            WHERE operation_id = ?
              AND status = 'reconciliation_required'
            """,
            ("accept:interview-1",),
        )
        assert event_update.rowcount == 1
        assert operation_update.rowcount == 1
        writer.commit()
    finally:
        writer.close()

    check = sqlite3.connect(path)
    try:
        persisted_event = check.execute(
            "SELECT status, version, active_action_operation_id "
            "FROM scheduling_events WHERE event_id = ?",
            (event.event_id,),
        ).fetchone()
        persisted_operation = check.execute(
            "SELECT status FROM external_action_operations WHERE operation_id = ?",
            ("accept:interview-1",),
        ).fetchone()
        effect_count = check.execute(
            "SELECT COUNT(*) FROM sandbox_calendar_effects WHERE operation_id = ?",
            ("accept:interview-1",),
        ).fetchone()[0]
    finally:
        check.close()
    assert persisted_event == ("accepted", 2, None)
    assert persisted_operation == ("succeeded",)
    assert effect_count == 1



def test_candidate_dashboard_discovers_pending_schedule_action_after_browser_restart_without_replay(
    tmp_path,
):
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    from threading import Thread
    from wsgiref.simple_server import WSGIRequestHandler, make_server

    path = tmp_path / "candidate-dashboard-pending-action.sqlite"
    database, events, _operations, provider, service, event = _stack(
        path, lambda _key, _attempt: SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT
    )
    assert service.accept("accept:interview-1", event.event_id, human_approved=True) is None
    events.create(_event("interview-2"))
    baseline = (
        database.connection.execute(
            "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
            ("accept:interview-1",),
        ).fetchone()[0],
        provider.effect_count("accept:interview-1"),
    )
    database.close()
    assert baseline == (1, 1)

    runtime = RuntimeCandidateApp(
        database_path=str(path),
        jobs=(),
        resolve_bearer=lambda token: {"secret": "candidate-1"}.get(token),
    )

    class QuietHandler(WSGIRequestHandler):
        def log_message(self, format, *args):
            pass

    server = make_server("127.0.0.1", 0, runtime, handler_class=QuietHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/sandbox/candidate")
            page.locator("#token").fill("secret")
            page.locator("#list-events").click()
            page.get_by_role("button", name="View event 1: interview-1").click()
            page.locator("#load-pending-schedule-action").click()
            page.get_by_text("Pending calendar action found", exact=False).wait_for()
            projection = json.loads(page.locator("#pending-schedule-action").text_content())
            assert projection == {
                "action": "accept",
                "operation_status": "reconciliation_required",
                "source_state_version": 1,
                "current_state_version": 1,
                "event_status": "proposed",
                "state_relation": "source",
                "target": None,
            }
            rendered = page.locator("#pending-schedule-action").text_content()
            assert "operation_id" not in rendered
            assert "provider" not in rendered

            # Browser reload discards all local state; the candidate can rediscover
            # the same durable action by selecting the event again.
            page.reload()
            page.locator("#token").fill("secret")
            page.locator("#list-events").click()
            page.get_by_role("button", name="View event 1: interview-1").click()
            page.locator("#load-pending-schedule-action").click()
            page.get_by_text("Pending calendar action found", exact=False).wait_for()

            page.get_by_role("button", name="View event 2: interview-2").click()
            page.locator("#load-pending-schedule-action").click()
            page.get_by_text("No pending calendar action was found", exact=False).wait_for()
            assert json.loads(page.locator("#pending-schedule-action").text_content()) == {
                "outcome": "none"
            }

            # Changing credentials clears the selected event and its discovery data.
            page.locator("#token").fill("")
            assert page.locator("#pending-schedule-action").text_content() == ""
            assert page.locator("#load-pending-schedule-action").is_disabled()
            browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=10)
        server.server_close()
        runtime.close()

    check = sqlite3.connect(path)
    try:
        final_counts = (
            check.execute(
                "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
                ("accept:interview-1",),
            ).fetchone()[0],
            check.execute(
                "SELECT COUNT(*) FROM sandbox_calendar_effects WHERE operation_id = ?",
                ("accept:interview-1",),
            ).fetchone()[0],
        )
    finally:
        check.close()
    assert final_counts == baseline


def test_candidate_dashboard_rejects_private_and_stale_schedule_action_projections(
    tmp_path,
):
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    from threading import Thread
    from wsgiref.simple_server import WSGIRequestHandler, make_server

    path = tmp_path / "candidate-dashboard-invalid-action.sqlite"
    database, _events, _operations, _provider, _service, event = _stack(path)
    database.close()
    baseline = path.read_bytes()
    runtime = RuntimeCandidateApp(
        database_path=str(path),
        jobs=(),
        resolve_bearer=lambda token: {"secret": "candidate-1"}.get(token),
    )

    class QuietHandler(WSGIRequestHandler):
        def log_message(self, format, *args):
            pass

    server = make_server("127.0.0.1", 0, runtime, handler_class=QuietHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/sandbox/candidate")
            page.locator("#token").fill("secret")
            page.locator("#list-events").click()
            page.get_by_role("button", name="View event 1: interview-1").click()

            mode = {"value": "private"}

            def invalid_projection(route):
                projection = {
                    "schema_version": 1,
                    "outcome": "pending",
                    "event_id": event.event_id,
                    "action": "accept",
                    "operation_status": "reconciliation_required",
                    "source_state_version": 1,
                    "current_state_version": 1,
                    "event_status": "proposed",
                    "state_relation": "source",
                    "target": None,
                }
                if mode["value"] == "private":
                    projection["operation_id"] = "must-not-render"
                else:
                    projection["current_state_version"] = 2
                    projection["event_status"] = "accepted"
                    projection["state_relation"] = "applied"
                route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps(projection),
                )

            page.route("**/v1/candidate/schedule-action*", invalid_projection)
            page.locator("#load-pending-schedule-action").click()
            page.get_by_text("Pending calendar action unavailable", exact=False).wait_for()
            assert page.locator("#pending-schedule-action").text_content() == ""
            assert "must-not-render" not in page.locator("body").text_content()

            # An internally consistent version+1 provider-applied projection is
            # still stale relative to the event snapshot selected in this browser.
            mode["value"] = "stale"
            page.locator("#load-pending-schedule-action").click()
            page.get_by_text("Pending calendar action unavailable", exact=False).wait_for()
            assert page.locator("#pending-schedule-action").text_content() == ""
            browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=10)
        server.server_close()
        runtime.close()
    assert path.read_bytes() == baseline


def _json_request(app, *, path, payload, token="secret"):
    raw = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode("utf-8")
    captured = {}
    environ = {
        "REQUEST_METHOD": "POST",
        "PATH_INFO": path,
        "QUERY_STRING": "",
        "CONTENT_LENGTH": str(len(raw)),
        "CONTENT_TYPE": "application/json",
        "HTTP_AUTHORIZATION": "" if token is None else f"Bearer {token}",
        "wsgi.input": BytesIO(raw),
    }

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = headers

    body = b"".join(app(environ, start_response))
    return (captured["status"], captured["headers"]), (
        None if not body else json.loads(body)
    )


def _runtime_with_event(path, plan=None):
    database, _events, _operations, _provider, _service, event = _stack(path)
    database.close()
    return RuntimeCandidateApp(
        database_path=str(path),
        jobs=(),
        resolve_bearer=lambda token: {
            "secret": "candidate-1",
            "foreign": "candidate-2",
        }.get(token),
        sandbox_calendar_outcome_plan=plan,
    ), event


def test_candidate_schedule_recovery_http_reconciles_present_evidence_without_replay(tmp_path):
    path = tmp_path / "candidate-present-recovery.sqlite"
    runtime, event = _runtime_with_event(
        path, lambda _key, _attempt: SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT
    )
    decision = {
        "schema_version": 1,
        "event_id": event.event_id,
        "state_version": 1,
        "decision": "accept",
        "confirm": True,
    }
    try:
        (status, headers), result = _json_request(
            runtime, path="/v1/candidate/schedule-event/decision", payload=decision
        )
        assert status == "202 Accepted"
        assert headers_dict(headers)["Cache-Control"] == "no-store"
        assert result == {"schema_version": 1, "outcome": "reconciliation_required"}

        (status, _), pending = _request(
            runtime, path="/v1/candidate/schedule-action", query="event_id=interview-1"
        )
        assert status == "200 OK"
        assert pending["outcome"] == "pending"
        assert pending["action"] == "accept"
        assert pending["operation_status"] == "reconciliation_required"
        assert pending["source_state_version"] == 1
        assert pending["state_relation"] == "source"
        assert "operation_id" not in pending and "provider_event_id" not in pending

        (status, headers), result = _json_request(
            runtime,
            path="/v1/candidate/schedule-action/reconcile",
            payload={**decision, "completed": True},
        )
        assert status == "200 OK"
        assert headers_dict(headers)["Cache-Control"] == "no-store"
        assert result == {"schema_version": 1, "outcome": "completed"}

        (status, _), empty = _request(
            runtime, path="/v1/candidate/schedule-action", query="event_id=interview-1"
        )
        assert status == "200 OK"
        assert empty == {"schema_version": 1, "outcome": "none"}
    finally:
        runtime.close()

    check = sqlite3.connect(path)
    try:
        event_row = check.execute(
            "SELECT status, version, active_action_operation_id FROM scheduling_events WHERE event_id = ?",
            ("interview-1",),
        ).fetchone()
        operation = check.execute(
            "SELECT status, resource_id, identity_fingerprint FROM external_action_operations WHERE action_type = ?",
            ("calendar.accept",),
        ).fetchone()
        operation_id = check.execute(
            "SELECT operation_id FROM external_action_operations WHERE action_type = ?",
            ("calendar.accept",),
        ).fetchone()[0]
        attempts = check.execute(
            "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()[0]
        effects = check.execute(
            "SELECT COUNT(*), COALESCE(SUM(replays), 0) FROM sandbox_calendar_effects"
        ).fetchone()
    finally:
        check.close()
    assert event_row == ("accepted", 2, None)
    assert operation[0] == "succeeded"
    assert operation[1] == "interview-1"
    assert isinstance(operation[2], str) and len(operation[2]) == 64
    assert attempts == 1
    assert effects == (1, 0)


def test_candidate_schedule_recovery_http_retries_only_after_verified_absence(tmp_path):
    path = tmp_path / "candidate-absent-recovery.sqlite"
    runtime, event = _runtime_with_event(
        path,
        lambda _key, attempt: (
            SandboxCalendarOutcome.INTERRUPTED_BEFORE_EFFECT
            if attempt == 1 else SandboxCalendarOutcome.SUCCESS
        ),
    )
    decision = {
        "schema_version": 1,
        "event_id": event.event_id,
        "state_version": 1,
        "decision": "accept",
        "confirm": True,
    }
    try:
        (status, _), result = _json_request(
            runtime, path="/v1/candidate/schedule-event/decision", payload=decision
        )
        assert status == "202 Accepted"
        assert result["outcome"] == "reconciliation_required"

        (status, _), pending = _request(
            runtime, path="/v1/candidate/schedule-action", query="event_id=interview-1"
        )
        assert status == "200 OK"
        assert pending["operation_status"] == "reconciliation_required"

        (status, _), result = _json_request(
            runtime,
            path="/v1/candidate/schedule-action/reconcile",
            payload={**decision, "completed": False},
        )
        assert status == "200 OK"
        assert result == {"schema_version": 1, "outcome": "not_completed"}

        (status, _), prepared = _request(
            runtime, path="/v1/candidate/schedule-action", query="event_id=interview-1"
        )
        assert status == "200 OK"
        assert prepared["outcome"] == "pending"
        assert prepared["operation_status"] == "prepared"
        assert prepared["state_relation"] == "source"

        (status, _), result = _json_request(
            runtime, path="/v1/candidate/schedule-event/decision", payload=decision
        )
        assert status == "200 OK"
        assert result == {"schema_version": 1, "outcome": "completed"}
    finally:
        runtime.close()

    check = sqlite3.connect(path)
    try:
        event_row = check.execute(
            "SELECT status, version, active_action_operation_id FROM scheduling_events WHERE event_id = ?",
            ("interview-1",),
        ).fetchone()
        operation_id = check.execute(
            "SELECT operation_id FROM external_action_operations WHERE action_type = ?",
            ("calendar.accept",),
        ).fetchone()[0]
        operation = check.execute(
            "SELECT status FROM external_action_operations WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()[0]
        attempts = check.execute(
            "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()[0]
        effects = check.execute(
            "SELECT COUNT(*), COALESCE(SUM(replays), 0) FROM sandbox_calendar_effects WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
    finally:
        check.close()
    assert event_row == ("accepted", 2, None)
    assert operation == "succeeded"
    assert attempts == 2
    assert effects == (1, 0)


def test_candidate_schedule_reconciliation_rejects_foreign_and_unattested_requests(tmp_path):
    path = tmp_path / "candidate-recovery-owner.sqlite"
    runtime, event = _runtime_with_event(
        path, lambda _key, _attempt: SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT
    )
    decision = {
        "schema_version": 1,
        "event_id": event.event_id,
        "state_version": 1,
        "decision": "accept",
        "confirm": True,
    }
    try:
        (status, _), result = _json_request(
            runtime, path="/v1/candidate/schedule-event/decision", payload=decision
        )
        assert status == "202 Accepted"
        assert result["outcome"] == "reconciliation_required"

        (status, _), foreign = _request(
            runtime,
            path="/v1/candidate/schedule-action",
            query="event_id=interview-1",
            token="foreign",
        )
        assert status == "404 Not Found"
        assert foreign == {"error": "not_found"}

        (status, _), missing_confirmation = _json_request(
            runtime,
            path="/v1/candidate/schedule-action/reconcile",
            payload={**decision, "completed": True, "confirm": False},
        )
        assert status == "400 Bad Request"
        assert missing_confirmation == {"error": "invalid_request"}

        (status, _), forged = _json_request(
            runtime,
            path="/v1/candidate/schedule-action/reconcile",
            payload={**decision, "completed": True, "provider_event_id": "forged"},
        )
        assert status == "400 Bad Request"
        assert forged == {"error": "invalid_request"}

        (status, _), result = _json_request(
            runtime,
            path="/v1/candidate/schedule-action/reconcile",
            payload={**decision, "completed": True},
        )
        assert status == "200 OK"
        assert result["outcome"] == "completed"
    finally:
        runtime.close()


def test_candidate_dashboard_submits_and_recovers_calendar_accept_after_browser_reload(tmp_path):
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    from threading import Thread
    from wsgiref.simple_server import WSGIRequestHandler, make_server

    path = tmp_path / "candidate-dashboard-calendar-recovery.sqlite"
    runtime, event = _runtime_with_event(
        path, lambda _key, _attempt: SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT
    )

    class QuietHandler(WSGIRequestHandler):
        def log_message(self, format, *args):
            pass

    server = make_server("127.0.0.1", 0, runtime, handler_class=QuietHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/sandbox/candidate")
            page.locator("#token").fill("secret")
            page.locator("#list-events").click()
            page.get_by_role("button", name="View event 1: interview-1").click()
            page.locator("#calendar-decision-confirm").check()
            page.locator("#calendar-accept").click()
            page.get_by_text("Pending calendar action found", exact=False).wait_for()
            assert page.locator("#calendar-accept").is_disabled()
            assert page.locator("#calendar-reconciliation-confirm").is_enabled()
            assert page.locator("#calendar-reconcile-completed").is_disabled()

            # A fresh browser document must rediscover the same durable ambiguity.
            page.reload()
            page.locator("#token").fill("secret")
            page.locator("#list-events").click()
            page.get_by_role("button", name="View event 1: interview-1").click()
            page.get_by_text("Pending calendar action found", exact=False).wait_for()
            assert page.locator("#calendar-accept").is_disabled()
            page.locator("#calendar-reconciliation-confirm").check()
            with page.expect_response(
                lambda response: response.url.endswith("/v1/candidate/schedule-action/reconcile")
            ) as reconciliation_response:
                page.locator("#calendar-reconcile-completed").click()
            response = reconciliation_response.value
            assert response.status == 200, response.text()
            try:
                page.get_by_text("Provider completion was verified", exact=False).wait_for(timeout=5000)
            except Exception as exc:
                raise AssertionError(
                    "reconciliation response succeeded but dashboard did not refresh: "
                    f"panel={page.locator('#calendar-reconciliation-state').text_content()!r}; "
                    f"detail={page.locator('#event-detail').text_content()!r}; "
                    f"result={page.locator('#result').text_content()!r}"
                ) from exc
            page.get_by_text('"status": "accepted"', exact=False).wait_for()
            assert '"state_version": 2' in page.locator("#event-detail").text_content()
            browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=10)
        server.server_close()
        runtime.close()

    check = sqlite3.connect(path)
    try:
        event_row = check.execute(
            "SELECT status, version, active_action_operation_id FROM scheduling_events WHERE event_id = ?",
            ("interview-1",),
        ).fetchone()
        operation_id = check.execute(
            "SELECT operation_id FROM external_action_operations WHERE action_type = ?",
            ("calendar.accept",),
        ).fetchone()[0]
        attempts = check.execute(
            "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()[0]
        effects = check.execute(
            "SELECT COUNT(*), COALESCE(SUM(replays), 0) FROM sandbox_calendar_effects WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
    finally:
        check.close()
    assert event_row == ("accepted", 2, None)
    assert attempts == 1
    assert effects == (1, 0)


def test_candidate_dashboard_reschedule_requires_offset_and_uses_selected_timezone(tmp_path):
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    from threading import Thread
    from wsgiref.simple_server import WSGIRequestHandler, make_server

    path = tmp_path / "candidate-dashboard-reschedule.sqlite"
    runtime, _event_value = _runtime_with_event(path)

    class QuietHandler(WSGIRequestHandler):
        def log_message(self, format, *args):
            pass

    server = make_server("127.0.0.1", 0, runtime, handler_class=QuietHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/sandbox/candidate")
            page.locator("#token").fill("secret")
            page.locator("#list-events").click()
            page.get_by_role("button", name="View event 1: interview-1").click()
            page.locator("#calendar-start-at").fill("2026-12-03T10:00:00")
            page.locator("#calendar-end-at").fill("2026-12-03T11:00:00+01:00")
            page.locator("#calendar-timezone-name").fill("Europe/Berlin")
            page.locator("#calendar-decision-confirm").check()
            assert page.locator("#calendar-reschedule").is_disabled()
            page.locator("#calendar-start-at").fill("2026-12-03T10:00:00+01:00")
            assert page.locator("#calendar-decision-confirm").is_checked() is False
            assert page.locator("#calendar-reschedule").is_disabled()
            page.locator("#calendar-decision-confirm").check()
            assert page.locator("#calendar-reschedule").is_enabled()
            page.locator("#calendar-reschedule").click()
            page.get_by_text('"status": "reschedule_requested"', exact=False).wait_for()
            assert '"state_version": 2' in page.locator("#event-detail").text_content()
            browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=10)
        server.server_close()
        runtime.close()

    check = sqlite3.connect(path)
    try:
        event_row = check.execute(
            "SELECT status, version, start_at, end_at, timezone_name FROM scheduling_events WHERE event_id = ?",
            ("interview-1",),
        ).fetchone()
        attempts = check.execute("SELECT COUNT(*) FROM sandbox_calendar_attempts").fetchone()[0]
        effects = check.execute("SELECT COUNT(*) FROM sandbox_calendar_effects").fetchone()[0]
    finally:
        check.close()
    assert event_row == (
        "reschedule_requested",
        2,
        "2026-12-03T09:00:00+00:00",
        "2026-12-03T10:00:00+00:00",
        "Europe/Berlin",
    )
    assert attempts == 1
    assert effects == 1


def headers_dict(headers):
    return dict(headers)


def test_candidate_schedule_recovery_openapi_publishes_discovery_and_reconciliation():
    paths = candidate_approval_openapi_document()["paths"]
    discovery = paths["/v1/candidate/schedule-action"]["get"]
    reconcile = paths["/v1/candidate/schedule-action/reconcile"]["post"]
    assert discovery["operationId"] == "discoverCandidateCalendarAction"
    assert reconcile["operationId"] == "reconcileCandidateCalendarAction"
    request = reconcile["requestBody"]["content"]["application/json"]["schema"]
    assert request["additionalProperties"] is False
    assert "completed" in request["required"]
    assert request["properties"]["confirm"] == {"const": True}
    assert request["properties"]["completed"] == {"type": "boolean"}


def test_candidate_dashboard_stale_snapshot_conflict_clears_decision_controls(tmp_path):
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    from threading import Thread
    from wsgiref.simple_server import WSGIRequestHandler, make_server

    path = tmp_path / "candidate-dashboard-stale-version.sqlite"
    runtime, _event_value = _runtime_with_event(path)

    class QuietHandler(WSGIRequestHandler):
        def log_message(self, format, *args):
            pass

    server = make_server("127.0.0.1", 0, runtime, handler_class=QuietHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/sandbox/candidate")
            page.locator("#token").fill("secret")
            page.locator("#list-events").click()
            page.get_by_role("button", name="View event 1: interview-1").click()
            page.wait_for_function(
                """() => document.querySelector("#event-detail")?.textContent.includes('"state_version": 1')"""
            )
            page.wait_for_function(
                """() => document.querySelector("#pending-schedule-action-state")?.textContent.includes("No pending calendar action was found")"""
            )
            assert '"state_version": 1' in page.locator("#event-detail").text_content()

            mutation = sqlite3.connect(path)
            try:
                mutation.execute(
                    "UPDATE scheduling_events SET version = 2 WHERE event_id = ?",
                    ("interview-1",),
                )
                mutation.commit()
            finally:
                mutation.close()

            page.locator("#calendar-decision-confirm").check()
            page.wait_for_function("() => !document.querySelector('#calendar-accept')?.disabled")
            with page.expect_response(
                lambda response: response.url.endswith("/v1/candidate/schedule-event/decision")
            ) as decision_response:
                page.locator("#calendar-accept").click()
            response = decision_response.value
            assert response.status == 409
            assert response.json() == {"error": "approval_conflict"}
            page.wait_for_function(
                """() => document.querySelector("#calendar-decision-state")?.textContent === "Stale or conflicting decision rejected." """
            )
            assert page.locator("#event-detail").text_content() == ""
            assert page.locator("#calendar-accept").is_disabled()

            page.locator("#list-events").click()
            page.get_by_role("button", name="View event 1: interview-1").click()
            page.wait_for_function(
                """() => document.querySelector("#event-detail")?.textContent.includes('"state_version": 2')"""
            )
            page.wait_for_function(
                """() => document.querySelector("#pending-schedule-action-state")?.textContent.includes("No pending calendar action was found")"""
            )
            assert '"state_version": 2' in page.locator("#event-detail").text_content()
            assert page.locator("#calendar-decision-confirm").is_enabled()
            browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=10)
        server.server_close()
        runtime.close()

    check = sqlite3.connect(path)
    try:
        event_row = check.execute(
            "SELECT status, version FROM scheduling_events WHERE event_id = ?",
            ("interview-1",),
        ).fetchone()
        attempts = check.execute("SELECT COUNT(*) FROM sandbox_calendar_attempts").fetchone()[0]
        effects = check.execute("SELECT COUNT(*) FROM sandbox_calendar_effects").fetchone()[0]
    finally:
        check.close()
    assert event_row == ("proposed", 2)
    assert attempts == 0
    assert effects == 0



def _candidate_calendar_live_action_worker(path, payload, ready, release, result_queue):
    """Run one sandbox calendar action and pause inside its provider transaction."""
    def plan(_operation_id, attempt):
        if attempt != 1:
            raise AssertionError("the spawned provider must execute exactly one attempt")
        ready.set()
        if not release.wait(10):
            raise TimeoutError("test did not release the sandbox provider")
        return SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT

    runtime = RuntimeCandidateApp(
        database_path=str(path),
        jobs=(),
        resolve_bearer=lambda token: {
            "secret": "candidate-1",
            "foreign": "candidate-2",
        }.get(token),
        sandbox_calendar_outcome_plan=plan,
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


@pytest.mark.parametrize(
    ("decision_name", "action_type"),
    [
        ("accept", "calendar.accept"),
        ("decline", "calendar.decline"),
        ("reschedule", "calendar.reschedule"),
    ],
)
def test_candidate_calendar_discovery_during_live_provider_and_corrupt_evidence_fails_closed(
    tmp_path, decision_name, action_type
):
    """A live provider claim is discoverable; corrupted committed evidence cannot reconcile."""
    import multiprocessing
    import threading

    path = tmp_path / f"calendar-live-evidence-{decision_name}.sqlite"
    database, _events, _operations, _provider, _service, event = _stack(path)
    database.close()
    runtime = RuntimeCandidateApp(
        database_path=str(path),
        jobs=(),
        resolve_bearer=lambda token: {
            "secret": "candidate-1",
            "foreign": "candidate-2",
        }.get(token),
    )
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
    ready = context.Event()
    release = context.Event()
    result_queue = context.Queue()
    worker = context.Process(
        target=_candidate_calendar_live_action_worker,
        args=(str(path), decision, ready, release, result_queue),
    )
    discovery_finished = threading.Event()
    discovery_result = {}

    def discover_while_provider_is_live():
        try:
            discovery_result["value"] = _request(
                runtime,
                path="/v1/candidate/schedule-action",
                query="event_id=interview-1",
            )
        except BaseException as exc:
            discovery_result["error"] = exc
        finally:
            discovery_finished.set()

    discovery = threading.Thread(
        target=discover_while_provider_is_live,
        name="candidate-calendar-live-discovery",
        daemon=True,
    )
    worker_started = False
    discovery_started = False
    try:
        worker.start()
        worker_started = True
        assert ready.wait(10), "spawned provider did not enter its write transaction"

        discovery.start()
        discovery_started = True
        completed_before_provider_commit = discovery_finished.wait(5)

        release.set()
        worker.join(timeout=10)
        if worker.is_alive():
            worker.terminate()
            worker.join(timeout=5)
        discovery.join(timeout=10)

        assert completed_before_provider_commit, (
            "read-only candidate discovery must not wait for a live provider writer"
        )
        assert worker.exitcode == 0
        worker_result = result_queue.get(timeout=5)
        assert not isinstance(worker_result, dict) or "worker_error" not in worker_result
        assert worker_result[0][0] == "202 Accepted"
        assert worker_result[1] == {
            "schema_version": 1,
            "outcome": "reconciliation_required",
        }

        assert "error" not in discovery_result
        (status, headers), pending = discovery_result["value"]
        assert status == "200 OK"
        assert headers_dict(headers)["Cache-Control"] == "no-store"
        assert pending["outcome"] == "pending"
        assert pending["action"] == decision_name
        assert pending["operation_status"] == "in_progress"
        assert pending["source_state_version"] == 1
        assert pending["state_relation"] == "source"
        assert "operation_id" not in pending
        assert "provider_event_id" not in pending

        (status, _), committed_pending = _request(
            runtime,
            path="/v1/candidate/schedule-action",
            query="event_id=interview-1",
        )
        assert status == "200 OK"
        assert committed_pending["operation_status"] == "reconciliation_required"
        assert committed_pending["action"] == decision_name

        connection = sqlite3.connect(path)
        try:
            operation_id = connection.execute(
                "SELECT operation_id FROM external_action_operations "
                "WHERE resource_id = ? AND action_type = ?",
                (event.event_id, action_type),
            ).fetchone()[0]
            row = connection.execute(
                "SELECT event_json FROM sandbox_calendar_effects WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()
            assert row is not None
            corrupted_event = json.loads(row[0])
            corrupted_event["event_id"] = "other-interview"
            connection.execute(
                "UPDATE sandbox_calendar_effects SET event_json = ? WHERE operation_id = ?",
                (
                    json.dumps(
                        corrupted_event,
                        ensure_ascii=False,
                        separators=(",", ":"),
                        sort_keys=True,
                    ),
                    operation_id,
                ),
            )
            connection.commit()
        finally:
            connection.close()

        for completed in (True, False):
            (status, headers), result = _json_request(
                runtime,
                path="/v1/candidate/schedule-action/reconcile",
                payload={**decision, "completed": completed},
            )
            assert status == "409 Conflict"
            assert headers_dict(headers)["Cache-Control"] == "no-store"
            assert result == {"error": "schedule_action_conflict"}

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
                "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()[0]
            effects = check.execute(
                "SELECT COUNT(*), COALESCE(SUM(replays), 0) "
                "FROM sandbox_calendar_effects WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()
        finally:
            check.close()
        assert event_row == ("proposed", 1, operation_id)
        assert operation == ("reconciliation_required", event.event_id)
        assert attempts == 1
        assert effects == (1, 0)
    finally:
        release.set()
        if worker_started and worker.is_alive():
            worker.terminate()
            worker.join(timeout=5)
        if discovery_started and discovery.is_alive():
            discovery.join(timeout=5)
        runtime.close()
        result_queue.close()
