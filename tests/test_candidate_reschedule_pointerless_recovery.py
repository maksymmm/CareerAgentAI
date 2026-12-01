"""Pointerless candidate reschedule recovery after terminal-write failure."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
import multiprocessing
import sqlite3

import pytest

from career_agent_ai.application.external_actions import ExternalActionService
from career_agent_ai.application.external_actions.external_action_operation import (
    ExternalActionOperation,
    ExternalActionStatus,
)
from career_agent_ai.application.runtime.composition import RuntimeCandidateApp
from career_agent_ai.application.scheduling.calendar_action_fingerprint import (
    calendar_action_fingerprint,
)
from career_agent_ai.application.scheduling.models import (
    ScheduleEvent,
    ScheduleEventType,
    ScheduleStatus,
)
from career_agent_ai.application.scheduling.scheduling_repository import (
    SchedulingOperationConflict,
)
from career_agent_ai.application.scheduling.scheduling_service import SchedulingService
from career_agent_ai.application.storage.sqlite_candidate_schedule_actions import (
    SQLiteCandidateScheduleActions,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_external_action_repository import (
    SQLiteExternalActionOperationRepository,
)
from career_agent_ai.application.storage.sqlite_sandbox_calendar_provider import (
    SQLiteSandboxCalendarProvider,
)
from career_agent_ai.application.storage.sqlite_scheduling_repository import (
    SQLiteSchedulingRepository,
)

_NOW = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
_OWNER = "candidate-pointerless-reschedule"


def _seed_pointerless_reschedule(path, *, event_id="event-pointerless-reschedule"):
    """Commit one sandbox reschedule effect while its terminal operation write fails."""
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
    source_start = _NOW + timedelta(days=2)
    source_end = source_start + timedelta(hours=1)
    event = ScheduleEvent(
        event_id=event_id,
        candidate_id=_OWNER,
        employer_name="Sandbox Logistics",
        event_type=ScheduleEventType.INTERVIEW,
        location="Karlsruhe",
        start_at=source_start,
        end_at=source_end,
        timezone_name="Europe/Berlin",
        status=ScheduleStatus.ACCEPTED,
        created_at=_NOW,
        updated_at=_NOW,
    )
    scheduling.create(event)
    target_start = _NOW + timedelta(days=8)
    target_end = target_start + timedelta(hours=1)
    operation_id = f"sandbox-reschedule-{event_id}"
    database.connection.execute(
        """
        CREATE TRIGGER fail_pointerless_reschedule_success
        BEFORE UPDATE OF status ON external_action_operations
        WHEN NEW.action_type = 'calendar.reschedule'
          AND NEW.status = 'succeeded'
        BEGIN
            SELECT RAISE(ABORT, 'simulated terminal success write failure');
        END
        """
    )
    database.connection.commit()

    assert service.reschedule(
        operation_id,
        event_id,
        start_at=target_start,
        end_at=target_end,
        timezone_name="Europe/Berlin",
        human_approved=True,
    ) is None

    operation = operations.get(operation_id)
    updated = scheduling.get(event_id)
    assert operation is not None
    assert operation.status == ExternalActionStatus.RECONCILIATION_REQUIRED
    assert updated is not None
    assert updated.status == ScheduleStatus.RESCHEDULE_REQUESTED
    assert updated.version == 2
    assert updated.start_at == target_start
    assert updated.end_at == target_end
    assert scheduling.get_active_action_operation_id(event_id, _OWNER) is None
    assert provider.effect_count(operation_id) == 1
    attempts = database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
        (operation_id,),
    ).fetchone()[0]
    assert attempts == 1

    database.connection.execute("DROP TRIGGER fail_pointerless_reschedule_success")
    database.connection.commit()
    database.close()
    return operation_id, source_start, source_end, target_start, target_end


def _runtime(path):
    return RuntimeCandidateApp(
        database_path=str(path),
        jobs=(),
        resolve_bearer=lambda token: _OWNER if token == "candidate-token" else None,
    )




def _concurrent_reconciliation_worker(
    path, event_id, action_fingerprint, ready, release, results
):
    """Submit one candidate reconciliation and pause at the terminal CAS write."""
    original_transition = SQLiteExternalActionOperationRepository.transition

    def synchronized_transition(
        repository,
        operation_id,
        expected_status,
        status,
        **kwargs,
    ):
        if (
            expected_status == ExternalActionStatus.RECONCILIATION_REQUIRED
            and status == ExternalActionStatus.SUCCEEDED
        ):
            ready.put(True)
            if not release.wait(20):
                raise TimeoutError("peer reconciliation did not reach the terminal write")
        return original_transition(
            repository, operation_id, expected_status, status, **kwargs
        )

    SQLiteExternalActionOperationRepository.transition = synchronized_transition
    runtime = _runtime(path)
    body = json.dumps(
        {
            "schema_version": 1,
            "event_id": event_id,
            "action_kind": "reschedule",
            "source_state_version": 1,
            "action_fingerprint": action_fingerprint,
            "confirm_completed": True,
        },
        separators=(",", ":"),
    ).encode("utf-8")
    captured = {}
    environ = {
        "REQUEST_METHOD": "POST",
        "PATH_INFO": "/v1/candidate/schedule-actions/reconcile",
        "QUERY_STRING": "",
        "CONTENT_LENGTH": str(len(body)),
        "CONTENT_TYPE": "application/json",
        "HTTP_AUTHORIZATION": "Bearer candidate-token",
        "wsgi.input": BytesIO(body),
    }

    def start_response(status, _headers, _exc_info=None):
        captured["status"] = status

    try:
        response = b"".join(runtime(environ, start_response))
        results.put((captured.get("status"), json.loads(response)))
    except BaseException as exc:
        results.put(("worker_error", type(exc).__name__, str(exc)))
        raise
    finally:
        runtime.close()


def test_pointerless_reschedule_recovery_is_owner_version_and_fingerprint_bound(tmp_path):
    path = tmp_path / "pointerless-reschedule.sqlite"
    operation_id, source_start, source_end, target_start, target_end = (
        _seed_pointerless_reschedule(path)
    )
    baseline = path.read_bytes()

    page = SQLiteCandidateScheduleActions(str(path)).list_page(user_id=_OWNER)
    assert len(page["items"]) == 1
    item = page["items"][0]
    assert item["action_kind"] == "reschedule"
    assert item["operation_status"] == "reconciliation_required"
    assert item["source_state_version"] == 1
    assert item["event"]["state_version"] == 1
    assert item["event"]["status"] == "accepted"
    assert item["event"]["start_at"] == source_start.isoformat()
    assert item["event"]["end_at"] == source_end.isoformat()
    assert item["target"] == {
        "start_at": target_start.isoformat(),
        "end_at": target_end.isoformat(),
        "timezone_name": "Europe/Berlin",
    }
    serialized = str(page)
    assert "operation_id" not in serialized
    assert "sandbox-reschedule-" not in serialized
    assert "provider_event_id" not in serialized
    assert "application_id" not in serialized
    assert path.read_bytes() == baseline

    runtime = _runtime(path)
    try:
        assert runtime.list_schedule_actions(user_id="another-candidate")["items"] == []
        with pytest.raises(KeyError):
            runtime.resolve_schedule_action_reconciliation(
                item["event"]["event_id"],
                user_id="another-candidate",
                action_kind="reschedule",
                source_state_version=1,
                action_fingerprint=item["action_fingerprint"],
            )
        with pytest.raises(SchedulingOperationConflict):
            runtime.resolve_schedule_action_reconciliation(
                item["event"]["event_id"],
                user_id=_OWNER,
                action_kind="reschedule",
                source_state_version=2,
                action_fingerprint=item["action_fingerprint"],
            )
        with pytest.raises(SchedulingOperationConflict):
            runtime.resolve_schedule_action_reconciliation(
                item["event"]["event_id"],
                user_id=_OWNER,
                action_kind="reschedule",
                source_state_version=1,
                action_fingerprint="0" * 64,
            )
        result = runtime.resolve_schedule_action_reconciliation(
            item["event"]["event_id"],
            user_id=_OWNER,
            action_kind="reschedule",
            source_state_version=1,
            action_fingerprint=item["action_fingerprint"],
        )
        assert result["schema_version"] == 1
        assert result["action_kind"] == "reschedule"
        assert result["operation_status"] == "succeeded"
        assert result["event"]["event_id"] == item["event"]["event_id"]
        assert result["event"]["state_version"] == 2
        assert result["event"]["status"] == "reschedule_requested"
        assert result["event"]["start_at"] == target_start.isoformat()
        assert result["event"]["end_at"] == target_end.isoformat()
        assert "provider_event_id" not in result["event"]
        assert "application_id" not in result["event"]
        assert "candidate_id" not in result["event"]
        assert "operation_id" not in result
        assert runtime.list_schedule_actions(user_id=_OWNER)["items"] == []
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
    assert event.status == ScheduleStatus.RESCHEDULE_REQUESTED
    assert event.version == 2
    assert event.start_at == target_start
    assert event.end_at == target_end
    assert attempts == 1
    assert effect == (0,)
    assert active is None
    database.close()


def test_pointerless_reschedule_discovery_rejects_duplicate_operations(tmp_path):
    path = tmp_path / "pointerless-reschedule-duplicate.sqlite"
    operation_id, *_ = _seed_pointerless_reschedule(path)
    database = SQLiteDatabase(str(path))
    operations = SQLiteExternalActionOperationRepository(database)
    original = operations.get(operation_id)
    assert original is not None
    duplicate_id = "sandbox-reschedule-duplicate"
    operations.create(
        ExternalActionOperation(
            operation_id=duplicate_id,
            action_type="calendar.reschedule",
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
        SQLiteCandidateScheduleActions(str(path)).list_page(user_id=_OWNER)
    runtime = _runtime(path)
    try:
        with pytest.raises(SchedulingOperationConflict):
            runtime.resolve_schedule_action_reconciliation(
                "event-pointerless-reschedule",
                user_id=_OWNER,
                action_kind="reschedule",
                source_state_version=1,
                action_fingerprint=calendar_action_fingerprint(
                    duplicate_id, "calendar.reschedule", original.payload
                ),
            )
    finally:
        runtime.close()


def test_pointerless_reschedule_does_not_discover_in_progress_operations(tmp_path):
    path = tmp_path / "pointerless-reschedule-in-progress.sqlite"
    operation_id, *_ = _seed_pointerless_reschedule(path)
    database = SQLiteDatabase(str(path))
    database.connection.execute(
        "UPDATE external_action_operations SET status = 'in_progress' WHERE operation_id = ?",
        (operation_id,),
    )
    database.connection.commit()
    database.close()

    assert SQLiteCandidateScheduleActions(str(path)).list_page(user_id=_OWNER)["items"] == []
    runtime = _runtime(path)
    try:
        with pytest.raises(SchedulingOperationConflict):
            runtime.resolve_schedule_action_reconciliation(
                "event-pointerless-reschedule",
                user_id=_OWNER,
                action_kind="reschedule",
                source_state_version=1,
                action_fingerprint="0" * 64,
            )
    finally:
        runtime.close()


def test_pointerless_reschedule_rechecks_event_version_after_snapshot(tmp_path, monkeypatch):
    path = tmp_path / "pointerless-reschedule-version-race.sqlite"
    operation_id, *_ = _seed_pointerless_reschedule(path)
    runtime = _runtime(path)
    item = runtime.list_schedule_actions(user_id=_OWNER)["items"][0]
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

    monkeypatch.setattr(SchedulingService, "get_event", advance_before_reconciliation_read)
    try:
        with pytest.raises(SchedulingOperationConflict):
            runtime.resolve_schedule_action_reconciliation(
                item["event"]["event_id"],
                user_id=_OWNER,
                action_kind="reschedule",
                source_state_version=1,
                action_fingerprint=item["action_fingerprint"],
            )
    finally:
        runtime.close()

    database = SQLiteDatabase(str(path))
    operation = SQLiteExternalActionOperationRepository(database).get(operation_id)
    event = SQLiteSchedulingRepository(database).get(item["event"]["event_id"])
    attempts = database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
        (operation_id,),
    ).fetchone()[0]
    assert calls == 2
    assert operation.status == ExternalActionStatus.RECONCILIATION_REQUIRED
    assert event.status == ScheduleStatus.RESCHEDULE_REQUESTED
    assert event.version == 3
    assert attempts == 1
    database.close()


def test_pointerless_reschedule_rechecks_active_pointer_after_provider_evidence(
    tmp_path, monkeypatch
):
    path = tmp_path / "pointerless-reschedule-pointer-race.sqlite"
    operation_id, *_ = _seed_pointerless_reschedule(path)
    runtime = _runtime(path)
    item = runtime.list_schedule_actions(user_id=_OWNER)["items"][0]
    original_verify = SchedulingService._verify_provider_evidence

    def claim_event_after_evidence(service, operation, current, completed, claimed_id):
        evidence = original_verify(service, operation, current, completed, claimed_id)
        connection = sqlite3.connect(path)
        try:
            connection.execute(
                "UPDATE scheduling_events SET active_action_operation_id = ? WHERE event_id = ?",
                ("concurrent-calendar-action", current.event_id),
            )
            connection.commit()
        finally:
            connection.close()
        return evidence

    monkeypatch.setattr(
        SchedulingService, "_verify_provider_evidence", claim_event_after_evidence
    )
    try:
        with pytest.raises(SchedulingOperationConflict, match="new calendar action claimed"):
            runtime.resolve_schedule_action_reconciliation(
                item["event"]["event_id"],
                user_id=_OWNER,
                action_kind="reschedule",
                source_state_version=1,
                action_fingerprint=item["action_fingerprint"],
            )
    finally:
        runtime.close()

    database = SQLiteDatabase(str(path))
    operation = SQLiteExternalActionOperationRepository(database).get(operation_id)
    event = SQLiteSchedulingRepository(database).get(item["event"]["event_id"])
    active = database.connection.execute(
        "SELECT active_action_operation_id FROM scheduling_events WHERE event_id = ?",
        (item["event"]["event_id"],),
    ).fetchone()[0]
    attempts = database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
        (operation_id,),
    ).fetchone()[0]
    assert operation.status == ExternalActionStatus.RECONCILIATION_REQUIRED
    assert event.status == ScheduleStatus.RESCHEDULE_REQUESTED
    assert event.version == 2
    assert active == "concurrent-calendar-action"
    assert attempts == 1
    database.close()


def test_pointerless_reschedule_lookup_uses_partial_expression_and_owner_indexes(tmp_path):
    path = tmp_path / "pointerless-reschedule-index.sqlite"
    database = SQLiteDatabase(str(path))
    SQLiteSchedulingRepository(database)
    repository = SQLiteExternalActionOperationRepository(database)
    operation_plan = database.connection.execute(
        """
        EXPLAIN QUERY PLAN
        SELECT operation_id
        FROM external_action_operations
        WHERE action_type = 'calendar.reschedule'
          AND status = 'reconciliation_required'
          AND json_valid(payload_json)
          AND json_extract(payload_json, '$.event_id') = ?
          AND json_extract(payload_json, '$.event_version') = ?
        LIMIT 2
        """,
        ("event-index", 1),
    ).fetchall()
    assert any(
        "idx_external_actions_reschedule_reconciliation_event_version" in row[3]
        for row in operation_plan
    )
    event_plan = database.connection.execute(
        """
        EXPLAIN QUERY PLAN
        SELECT event_id
        FROM scheduling_events INDEXED BY idx_scheduling_candidate_pointerless_reschedule
        WHERE candidate_id = ?
          AND event_id > ?
          AND active_action_operation_id IS NULL
          AND status = 'reschedule_requested'
          AND version > 1
        ORDER BY event_id
        LIMIT ?
        """,
        (_OWNER, "", 26),
    ).fetchall()
    assert any(
        "idx_scheduling_candidate_pointerless_reschedule" in row[3]
        for row in event_plan
    )
    assert repository.find_reconciliation_required_for_event(
        "event-index", 1, action_type="calendar.reschedule"
    ) == ()
    database.close()

def test_concurrent_pointerless_reconciliation_returns_one_success_and_one_conflict(
    tmp_path,
):
    path = tmp_path / "pointerless-reschedule-concurrent-reconciliation.sqlite"
    operation_id, *_ = _seed_pointerless_reschedule(path)
    item = SQLiteCandidateScheduleActions(str(path)).list_page(user_id=_OWNER)[
        "items"
    ][0]

    context = multiprocessing.get_context("spawn")
    ready = context.Queue()
    release = context.Event()
    results = context.Queue()
    processes = [
        context.Process(
            target=_concurrent_reconciliation_worker,
            args=(
                str(path),
                item["event"]["event_id"],
                item["action_fingerprint"],
                ready,
                release,
                results,
            ),
        )
        for _ in range(2)
    ]

    try:
        for process in processes:
            process.start()
        assert ready.get(timeout=30) is True
        assert ready.get(timeout=30) is True
    finally:
        release.set()

    responses = [results.get(timeout=30) for _ in processes]
    for process in processes:
        process.join(timeout=30)
        if process.is_alive():
            process.terminate()
            process.join(timeout=5)
        assert process.exitcode == 0

    assert sorted(response[0] for response in responses) == [
        "200 OK",
        "409 Conflict",
    ]
    success = next(response[1] for response in responses if response[0] == "200 OK")
    conflict = next(response[1] for response in responses if response[0] == "409 Conflict")
    assert success["operation_status"] == "succeeded"
    assert success["action_kind"] == "reschedule"
    assert conflict == {"error": "schedule_action_conflict"}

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
    assert event.status == ScheduleStatus.RESCHEDULE_REQUESTED
    assert event.version == 2
    assert attempts == 1
    assert effect == (0,)
    assert active is None
    database.close()
    assert SQLiteCandidateScheduleActions(str(path)).list_page(user_id=_OWNER)[
        "items"
    ] == []

