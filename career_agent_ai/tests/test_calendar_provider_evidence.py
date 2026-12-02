from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json

import pytest

from career_agent_ai.application.external_actions import ExternalActionService, ExternalActionStatus
from career_agent_ai.application.scheduling import (
    CalendarEvidenceState,
    CalendarReconciliationEvidenceError,
    PreCalendarActionError,
    ScheduleEvent,
    ScheduleEventType,
    ScheduleStatus,
    SchedulingService,
)
from career_agent_ai.application.scheduling.fake_calendar_adapter import FakeCalendarAdapter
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


def _event() -> ScheduleEvent:
    start = datetime(2026, 11, 20, 17, 0, tzinfo=timezone.utc)
    return ScheduleEvent(
        event_id="interview-evidence",
        candidate_id="candidate-1",
        employer_name="Sandbox GmbH",
        event_type=ScheduleEventType.INTERVIEW,
        location="Sandbox video room",
        start_at=start,
        end_at=start + timedelta(hours=1),
        timezone_name="Europe/Berlin",
        application_id="application-1",
        created_at=datetime(2026, 11, 19, tzinfo=timezone.utc),
        updated_at=datetime(2026, 11, 19, tzinfo=timezone.utc),
    )


def _stack(database, plan=None):
    provider = SQLiteSandboxCalendarProvider(database, plan)
    events = SQLiteSchedulingRepository(database)
    operations = SQLiteExternalActionOperationRepository(database)
    external = ExternalActionService(
        operations, SchedulingService.action_adapter(provider, events)
    )
    service = SchedulingService(
        events, provider, external, require_provider_evidence=True
    )
    return service, provider, operations


def test_timeout_after_calendar_effect_requires_matching_evidence(tmp_path):
    path = str(tmp_path / "calendar.db")
    database = SQLiteDatabase(path)
    service, provider, operations = _stack(
        database,
        lambda _key, _attempt: SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT,
    )
    service.add_event(_event())
    assert service.accept(
        "accept:evidence", "interview-evidence", human_approved=True
    ) is None
    assert operations.get("accept:evidence").status == ExternalActionStatus.RECONCILIATION_REQUIRED
    assert provider.effect_count("accept:evidence") == 1
    database.close()

    database = SQLiteDatabase(path)
    service, provider, operations = _stack(database)
    evidence = provider.verify_calendar_action("accept:evidence")
    assert evidence.state == CalendarEvidenceState.PRESENT
    with pytest.raises(CalendarReconciliationEvidenceError, match="no calendar effect"):
        service.resolve_reconciliation("accept:evidence", completed=False)
    resolved = service.resolve_reconciliation("accept:evidence", completed=True)
    assert resolved.status == ExternalActionStatus.SUCCEEDED
    assert resolved.result["provider_event_id"] == "fake-interview-evidence"
    assert provider.effect_count("accept:evidence") == 1


def test_interruption_before_calendar_effect_can_reopen_and_retry(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "calendar.db"))
    service, provider, operations = _stack(
        database,
        lambda _key, attempt: (
            SandboxCalendarOutcome.INTERRUPTED_BEFORE_EFFECT
            if attempt == 1
            else SandboxCalendarOutcome.SUCCESS
        ),
    )
    service.add_event(_event())
    assert service.accept(
        "accept:evidence", "interview-evidence", human_approved=True
    ) is None
    assert provider.verify_calendar_action(
        "accept:evidence"
    ).state == CalendarEvidenceState.ABSENT_CONFIRMED
    with pytest.raises(CalendarReconciliationEvidenceError, match="no evidence"):
        service.resolve_reconciliation("accept:evidence", completed=True)
    assert service.resolve_reconciliation(
        "accept:evidence", completed=False
    ).status == ExternalActionStatus.PREPARED
    accepted = service.accept(
        "accept:evidence", "interview-evidence", human_approved=True
    )
    assert accepted is not None and accepted.status == ScheduleStatus.ACCEPTED
    assert provider.effect_count("accept:evidence") == 1


def test_calendar_provider_replays_and_rejects_changed_intent(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "calendar.db"))
    provider = SQLiteSandboxCalendarProvider(database)
    source = _event()
    delivered = provider.accept("accept:evidence", source)
    assert provider.accept("accept:evidence", source) == delivered
    with pytest.raises(PreCalendarActionError, match="different calendar intent"):
        provider.accept(
            "accept:evidence", replace(source, location="Changed location")
        )
    assert provider.effect_count("accept:evidence") == 1


def test_calendar_provider_confirms_absence_and_rejects_nested_lookup(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "calendar.db"))
    provider = SQLiteSandboxCalendarProvider(
        database,
        lambda _key, _attempt: SandboxCalendarOutcome.NO_EFFECT,
    )
    with pytest.raises(PreCalendarActionError, match="no calendar effect"):
        provider.decline("decline:evidence", _event())
    assert provider.verify_calendar_action(
        "decline:evidence"
    ).state == CalendarEvidenceState.ABSENT_CONFIRMED
    database.connection.execute("BEGIN")
    with pytest.raises(PreCalendarActionError, match="inside a transaction"):
        provider.verify_calendar_action("decline:evidence")
    database.connection.rollback()


def test_no_effect_binds_reschedule_source_intent(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "calendar.db"))
    provider = SQLiteSandboxCalendarProvider(
        database,
        lambda _key, attempt: (
            SandboxCalendarOutcome.NO_EFFECT
            if attempt == 1
            else SandboxCalendarOutcome.SUCCESS
        ),
    )
    source = _event()
    target = source.start_at + timedelta(days=1)
    with pytest.raises(PreCalendarActionError, match="no calendar effect"):
        provider.reschedule(
            "reschedule:evidence", source, target, None, "Europe/Berlin"
        )
    changed_source = replace(
        source,
        start_at=source.start_at + timedelta(hours=2),
        end_at=source.end_at + timedelta(hours=2),
    )
    with pytest.raises(PreCalendarActionError, match="different calendar intent"):
        provider.reschedule(
            "reschedule:evidence", changed_source, target, None, "Europe/Berlin"
        )
    assert provider.effect_count("reschedule:evidence") == 0


def test_evidence_cannot_replace_existing_provider_event_id(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "calendar.db"))
    service, provider, operations = _stack(
        database,
        lambda _key, _attempt: SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT,
    )
    source = replace(_event(), provider_event_id="provider-existing")
    service.add_event(source)
    assert service.accept(
        "accept:evidence", source.event_id, human_approved=True
    ) is None
    row = database.connection.execute(
        "SELECT event_json FROM sandbox_calendar_effects WHERE operation_id = ?",
        ("accept:evidence",),
    ).fetchone()
    corrupted_event = replace(
        SQLiteSandboxCalendarProvider._decode_event(row[0]),
        provider_event_id="provider-other",
    )
    corrupted_json = SQLiteSandboxCalendarProvider._encode_event(corrupted_event)
    database.connection.execute(
        "UPDATE sandbox_calendar_effects SET event_json = ?, event_digest = ? "
        "WHERE operation_id = ?",
        (
            corrupted_json,
            SQLiteSandboxCalendarProvider._event_digest(corrupted_json),
            "accept:evidence",
        ),
    )
    database.connection.commit()

    with pytest.raises(CalendarReconciliationEvidenceError, match="existing provider"):
        service.resolve_reconciliation("accept:evidence", completed=True)
    assert operations.get("accept:evidence").status == ExternalActionStatus.RECONCILIATION_REQUIRED


def test_calendar_evidence_rejects_event_payload_tampering_and_replay(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "calendar.db"))
    provider = SQLiteSandboxCalendarProvider(
        database,
        lambda _key, _attempt: SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT,
    )
    source = _event()
    with pytest.raises(TimeoutError):
        provider.accept("accept:tamper", source)
    row = database.connection.execute(
        "SELECT event_json FROM sandbox_calendar_effects WHERE operation_id = ?",
        ("accept:tamper",),
    ).fetchone()
    corrupted = json.loads(row[0])
    corrupted["location"] = "Unapproved location"
    corrupted_json = json.dumps(
        corrupted, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    )
    database.connection.execute(
        "UPDATE sandbox_calendar_effects SET event_json = ? WHERE operation_id = ?",
        (corrupted_json, "accept:tamper"),
    )
    database.connection.commit()

    with pytest.raises(PreCalendarActionError, match="digest"):
        provider.verify_calendar_action("accept:tamper")
    with pytest.raises(PreCalendarActionError, match="digest"):
        provider.accept("accept:tamper", source)
    replay_count = database.connection.execute(
        "SELECT replays FROM sandbox_calendar_effects WHERE operation_id = ?",
        ("accept:tamper",),
    ).fetchone()[0]
    assert replay_count == 0


def test_calendar_evidence_requires_matching_intent_fingerprint(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "calendar.db"))
    provider = SQLiteSandboxCalendarProvider(database)
    provider.accept("accept:fingerprint", _event())
    database.connection.execute(
        "UPDATE sandbox_calendar_effects SET fingerprint = ? WHERE operation_id = ?",
        ("0" * 64, "accept:fingerprint"),
    )
    database.connection.commit()

    with pytest.raises(PreCalendarActionError, match="fingerprint"):
        provider.verify_calendar_action("accept:fingerprint")


def test_calendar_evidence_rejects_orphaned_effects_and_attempts(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "calendar.db"))
    provider = SQLiteSandboxCalendarProvider(database)
    provider.accept("accept:orphan", _event())
    database.connection.execute(
        "DELETE FROM sandbox_calendar_intents WHERE operation_id = ?",
        ("accept:orphan",),
    )
    database.connection.commit()

    with pytest.raises(PreCalendarActionError, match="orphaned"):
        provider.verify_calendar_action("accept:orphan")


def test_calendar_evidence_requires_effect_consistent_attempt_history(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "calendar.db"))
    provider = SQLiteSandboxCalendarProvider(database)
    provider.accept("accept:attempts", _event())
    database.connection.execute(
        "UPDATE sandbox_calendar_attempts SET outcome = ? WHERE operation_id = ?",
        (SandboxCalendarOutcome.NO_EFFECT.value, "accept:attempts"),
    )
    database.connection.commit()

    with pytest.raises(PreCalendarActionError, match="attempt history"):
        provider.verify_calendar_action("accept:attempts")


def test_calendar_evidence_rejects_duplicate_json_even_with_matching_digest(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "calendar.db"))
    provider = SQLiteSandboxCalendarProvider(database)
    provider.accept("accept:duplicate-json", _event())
    row = database.connection.execute(
        "SELECT event_json FROM sandbox_calendar_effects WHERE operation_id = ?",
        ("accept:duplicate-json",),
    ).fetchone()
    duplicated_json = row[0].replace(
        '"location":"Sandbox video room"',
        '"location":"Sandbox video room","location":"Forged room"',
    )
    database.connection.execute(
        "UPDATE sandbox_calendar_effects SET event_json = ?, event_digest = ? "
        "WHERE operation_id = ?",
        (
            duplicated_json,
            SQLiteSandboxCalendarProvider._event_digest(duplicated_json),
            "accept:duplicate-json",
        ),
    )
    database.connection.commit()

    with pytest.raises(PreCalendarActionError, match="payload is malformed"):
        provider.verify_calendar_action("accept:duplicate-json")


def _seed_legacy_calendar_effect(path: str, event_json: str) -> None:
    database = SQLiteDatabase(path)
    connection = database.connection
    connection.execute(
        "CREATE TABLE sandbox_calendar_intents ("
        "operation_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL)"
    )
    connection.execute(
        "CREATE TABLE sandbox_calendar_attempts ("
        "operation_id TEXT NOT NULL, attempt_no INTEGER NOT NULL, outcome TEXT NOT NULL, "
        "PRIMARY KEY(operation_id, attempt_no))"
    )
    connection.execute(
        "CREATE TABLE sandbox_calendar_effects ("
        "operation_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, action TEXT NOT NULL, "
        "event_json TEXT NOT NULL, replays INTEGER NOT NULL DEFAULT 0)"
    )
    fingerprint = "a" * 64
    connection.execute(
        "INSERT INTO sandbox_calendar_intents VALUES (?, ?)",
        ("legacy:effect", fingerprint),
    )
    connection.execute(
        "INSERT INTO sandbox_calendar_attempts VALUES (?, ?, ?)",
        ("legacy:effect", 1, SandboxCalendarOutcome.SUCCESS.value),
    )
    connection.execute(
        "INSERT INTO sandbox_calendar_effects "
        "(operation_id, fingerprint, action, event_json) VALUES (?, ?, ?, ?)",
        ("legacy:effect", fingerprint, "accept", event_json),
    )
    connection.commit()
    database.close()


def test_legacy_calendar_effect_schema_backfills_canonical_digest(tmp_path):
    path = str(tmp_path / "legacy-calendar.db")
    delivered = FakeCalendarAdapter().accept("legacy:effect", _event())
    event_json = SQLiteSandboxCalendarProvider._encode_event(delivered)
    _seed_legacy_calendar_effect(path, event_json)

    database = SQLiteDatabase(path)
    provider = SQLiteSandboxCalendarProvider(database)
    evidence = provider.verify_calendar_action("legacy:effect")

    assert evidence.state == CalendarEvidenceState.PRESENT
    assert evidence.event == delivered
    stored_digest = database.connection.execute(
        "SELECT event_digest FROM sandbox_calendar_effects WHERE operation_id = ?",
        ("legacy:effect",),
    ).fetchone()[0]
    assert stored_digest == SQLiteSandboxCalendarProvider._event_digest(event_json)


def test_legacy_calendar_migration_does_not_bless_malformed_effect(tmp_path):
    path = str(tmp_path / "legacy-malformed-calendar.db")
    _seed_legacy_calendar_effect(path, '{"event_id":"forged"}')

    database = SQLiteDatabase(path)
    provider = SQLiteSandboxCalendarProvider(database)
    stored_digest = database.connection.execute(
        "SELECT event_digest FROM sandbox_calendar_effects WHERE operation_id = ?",
        ("legacy:effect",),
    ).fetchone()[0]

    assert stored_digest is None
    with pytest.raises(PreCalendarActionError, match="digest"):
        provider.verify_calendar_action("legacy:effect")
