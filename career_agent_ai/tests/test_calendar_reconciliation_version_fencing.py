from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import sqlite3

import pytest

from career_agent_ai.application.external_actions import (
    ExternalActionService,
    ExternalActionStatus,
)
from career_agent_ai.application.scheduling import (
    ScheduleEvent,
    ScheduleEventType,
    ScheduleStatus,
    SchedulingService,
)
from career_agent_ai.application.scheduling.calendar_adapter import (
    CalendarReconciliationEvidenceError,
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


BASE = datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)
OPERATION_ID = "accept:event-1"


def _sandbox_stack(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "calendar.sqlite"))
    repository = SQLiteSchedulingRepository(database)
    operations = SQLiteExternalActionOperationRepository(database)
    provider = SQLiteSandboxCalendarProvider(
        database,
        lambda _operation_id, _attempt: SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT,
    )
    external = ExternalActionService(
        operations,
        SchedulingService.action_adapter(provider, repository),
    )
    service = SchedulingService(
        repository, provider, external, require_provider_evidence=True
    )
    event = ScheduleEvent(
        event_id="event-1",
        candidate_id="candidate-1",
        employer_name="Sandbox GmbH",
        event_type=ScheduleEventType.INTERVIEW,
        location="Sandbox video room",
        start_at=BASE,
        end_at=BASE + timedelta(hours=1),
        timezone_name="Europe/Berlin",
        created_at=BASE - timedelta(days=1),
        updated_at=BASE - timedelta(days=1),
    )
    service.add_event(event)
    return database, repository, operations, provider, service, event


def _leave_provider_effect_ambiguous(service, operations):
    service.accept(OPERATION_ID, "event-1", human_approved=True)
    operation = operations.get(OPERATION_ID)
    assert operation is not None
    assert operation.status == ExternalActionStatus.RECONCILIATION_REQUIRED
    return operation


def _attempt_count(database):
    return database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
        (OPERATION_ID,),
    ).fetchone()[0]


def test_valid_provider_evidence_reconciles_exact_source_plus_one_version(tmp_path):
    database, repository, operations, provider, service, event = _sandbox_stack(tmp_path)
    try:
        _leave_provider_effect_ambiguous(service, operations)

        evidence = provider.verify_calendar_action(OPERATION_ID)
        assert evidence.event is not None
        assert evidence.event.version == 2

        # Reopen the database to prove provider evidence survives restart
        # before reconciliation, without invoking the calendar provider again.
        database.close()
        database = SQLiteDatabase(str(tmp_path / "calendar.sqlite"))
        repository = SQLiteSchedulingRepository(database)
        operations = SQLiteExternalActionOperationRepository(database)
        provider = SQLiteSandboxCalendarProvider(database)
        external = ExternalActionService(
            operations, SchedulingService.action_adapter(provider, repository)
        )
        service = SchedulingService(
            repository, provider, external, require_provider_evidence=True
        )

        resolved = service.resolve_reconciliation(OPERATION_ID, completed=True)

        assert resolved.status == ExternalActionStatus.SUCCEEDED
        persisted = repository.get(event.event_id)
        assert persisted is not None
        assert persisted.status == ScheduleStatus.ACCEPTED
        assert persisted.version == 2
        assert persisted.provider_event_id == evidence.event.provider_event_id
        assert provider.effect_count(OPERATION_ID) == 1
        assert _attempt_count(database) == 1
    finally:
        database.close()


def test_provider_evidence_with_a_later_event_version_is_rejected(tmp_path):
    database, repository, operations, provider, service, event = _sandbox_stack(tmp_path)
    try:
        _leave_provider_effect_ambiguous(service, operations)
        row = database.connection.execute(
            "SELECT event_json FROM sandbox_calendar_effects WHERE operation_id = ?",
            (OPERATION_ID,),
        ).fetchone()
        assert row is not None
        delivered = json.loads(row[0])
        delivered["version"] = 3
        database.connection.execute(
            "UPDATE sandbox_calendar_effects SET event_json = ? WHERE operation_id = ?",
            (
                json.dumps(
                    delivered, ensure_ascii=False, separators=(",", ":"), sort_keys=True
                ),
                OPERATION_ID,
            ),
        )
        database.connection.commit()

        with pytest.raises(
            CalendarReconciliationEvidenceError, match="unexpected event version"
        ):
            service.resolve_reconciliation(OPERATION_ID, completed=True)

        persisted = repository.get(event.event_id)
        assert persisted is not None
        assert persisted.status == ScheduleStatus.PROPOSED
        assert persisted.version == 1
        assert operations.get(OPERATION_ID).status == ExternalActionStatus.RECONCILIATION_REQUIRED
        assert provider.effect_count(OPERATION_ID) == 1
        assert _attempt_count(database) == 1
    finally:
        database.close()


def test_later_same_slot_event_version_cannot_complete_old_calendar_action(tmp_path):
    database, repository, operations, provider, service, event = _sandbox_stack(tmp_path)
    try:
        _leave_provider_effect_ambiguous(service, operations)
        evidence = provider.verify_calendar_action(OPERATION_ID)
        assert evidence.event is not None
        assert evidence.event.status == ScheduleStatus.ACCEPTED
        assert evidence.event.version == 2

        # Model a later durable same-slot revision that copied the provider ID
        # but did not pass through the operation-bound attachment checkpoint.
        # Matching status, slot, and provider ID alone must not prove provenance.
        database.connection.execute(
            """
            UPDATE scheduling_events
            SET status = ?, provider_event_id = ?, version = ?,
                active_action_operation_id = NULL,
                reservation_start_epoch_us = NULL,
                reservation_end_epoch_us = NULL
            WHERE event_id = ?
            """,
            (
                evidence.event.status.value,
                evidence.event.provider_event_id,
                evidence.event.version + 1,
                event.event_id,
            ),
        )
        database.connection.commit()
        assert not repository.has_provider_id_checkpoint(
            event.event_id,
            OPERATION_ID,
            evidence.event.provider_event_id,
            source_version=event.version,
            attached_version=evidence.event.version + 1,
        )

        with pytest.raises(
            CalendarReconciliationEvidenceError, match="version no longer matches"
        ):
            service.resolve_reconciliation(OPERATION_ID, completed=True)

        persisted = repository.get(event.event_id)
        assert persisted is not None
        assert persisted.status == ScheduleStatus.ACCEPTED
        assert persisted.version == 3
        assert operations.get(OPERATION_ID).status == ExternalActionStatus.RECONCILIATION_REQUIRED
        assert provider.effect_count(OPERATION_ID) == 1
        assert _attempt_count(database) == 1
    finally:
        database.close()


def test_reconciliation_retry_accepts_verified_provider_id_attachment_checkpoint(
    tmp_path, monkeypatch
):
    database, repository, operations, provider, service, event = _sandbox_stack(tmp_path)
    try:
        _leave_provider_effect_ambiguous(service, operations)
        evidence = provider.verify_calendar_action(OPERATION_ID)
        assert evidence.event is not None

        # Simulate the provider/event commit before the external ledger terminal write.
        source = repository.get(event.event_id)
        assert source is not None
        locally_completed = source.transition(ScheduleStatus.ACCEPTED)
        repository.complete_action(
            locally_completed, OPERATION_ID, expected_version=source.version
        )

        original_resolve = service._external_actions.resolve_reconciliation
        calls = 0

        def fail_first_ledger_transition(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise OSError("synthetic terminal ledger write failure")
            return original_resolve(*args, **kwargs)

        monkeypatch.setattr(
            service._external_actions,
            "resolve_reconciliation",
            fail_first_ledger_transition,
        )
        with pytest.raises(OSError, match="terminal ledger write failure"):
            service.resolve_reconciliation(OPERATION_ID, completed=True)

        checkpoint = repository.get(event.event_id)
        assert checkpoint is not None
        assert checkpoint.status == ScheduleStatus.ACCEPTED
        assert checkpoint.version == 3
        assert checkpoint.provider_event_id == evidence.event.provider_event_id
        assert operations.get(OPERATION_ID).status == ExternalActionStatus.RECONCILIATION_REQUIRED
        assert repository.has_provider_id_checkpoint(
            event.event_id,
            OPERATION_ID,
            evidence.event.provider_event_id,
            source_version=event.version,
            attached_version=checkpoint.version,
        )
        assert not repository.has_provider_id_checkpoint(
            event.event_id,
            "accept:other-operation",
            evidence.event.provider_event_id,
            source_version=event.version,
            attached_version=checkpoint.version,
        )
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            database.connection.execute(
                """
                UPDATE scheduling_provider_id_checkpoints
                SET provider_event_id = ?
                WHERE event_id = ? AND operation_id = ?
                """,
                ("provider-forged", event.event_id, OPERATION_ID),
            )
        database.connection.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            database.connection.execute(
                """
                DELETE FROM scheduling_provider_id_checkpoints
                WHERE event_id = ? AND operation_id = ?
                """,
                (event.event_id, OPERATION_ID),
            )
        database.connection.rollback()

        # The marker and event attachment must commit together and survive restart.
        database.close()
        database = SQLiteDatabase(str(tmp_path / "calendar.sqlite"))
        repository = SQLiteSchedulingRepository(database)
        operations = SQLiteExternalActionOperationRepository(database)
        provider = SQLiteSandboxCalendarProvider(database)
        external = ExternalActionService(
            operations, SchedulingService.action_adapter(provider, repository)
        )
        service = SchedulingService(
            repository, provider, external, require_provider_evidence=True
        )

        resolved = service.resolve_reconciliation(OPERATION_ID, completed=True)

        assert resolved.status == ExternalActionStatus.SUCCEEDED
        assert repository.get(event.event_id).version == 3
        assert provider.effect_count(OPERATION_ID) == 1
        assert _attempt_count(database) == 1
    finally:
        database.close()
