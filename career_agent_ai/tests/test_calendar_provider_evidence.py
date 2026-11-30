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
    with pytest.raises(ValueError, match="durable effect"):
        provider.accept(
            "accept:evidence", replace(source, location="Changed location")
        )
    assert provider.effect_count("accept:evidence") == 1
    assert database.connection.execute(
        "SELECT replays FROM sandbox_calendar_effects WHERE operation_id = ?",
        ("accept:evidence",),
    ).fetchone() == (1,)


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
    corrupted = json.loads(row[0])
    corrupted["provider_event_id"] = "provider-other"
    database.connection.execute(
        "UPDATE sandbox_calendar_effects SET event_json = ? WHERE operation_id = ?",
        (json.dumps(corrupted), "accept:evidence"),
    )
    database.connection.commit()

    with pytest.raises(CalendarReconciliationEvidenceError, match="existing provider"):
        service.resolve_reconciliation("accept:evidence", completed=True)
    assert operations.get("accept:evidence").status == ExternalActionStatus.RECONCILIATION_REQUIRED


@pytest.mark.parametrize(
    "corruption",
    [
        "duplicate_member",
        "unknown_member",
        "missing_nullable_member",
        "boolean_version",
        "out_of_range_version",
        "non_finite_version",
        "nested_value",
        "oversized_snapshot",
    ],
)
def test_malformed_calendar_effect_evidence_fails_closed(tmp_path, corruption):
    database = SQLiteDatabase(str(tmp_path / "calendar.db"))
    service, provider, operations = _stack(
        database,
        lambda _key, _attempt: SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT,
    )
    source = _event()
    service.add_event(source)
    assert service.accept(
        "accept:evidence", source.event_id, human_approved=True
    ) is None
    row = database.connection.execute(
        "SELECT event_json FROM sandbox_calendar_effects WHERE operation_id = ?",
        ("accept:evidence",),
    ).fetchone()
    encoded = row[0]
    value = json.loads(encoded)

    if corruption == "duplicate_member":
        encoded = encoded.replace(
            '"status":"accepted"',
            '"status":"declined","sta\\u0074us":"accepted"',
            1,
        )
    elif corruption == "unknown_member":
        value["unexpected"] = "not part of the persisted event schema"
        encoded = json.dumps(value, separators=(",", ":"), sort_keys=True)
    elif corruption == "missing_nullable_member":
        del value["end_at"]
        encoded = json.dumps(value, separators=(",", ":"), sort_keys=True)
    elif corruption == "boolean_version":
        value["version"] = True
        encoded = json.dumps(value, separators=(",", ":"), sort_keys=True)
    elif corruption == "out_of_range_version":
        value["version"] = 1 << 63
        encoded = json.dumps(value, separators=(",", ":"), sort_keys=True)
    elif corruption == "non_finite_version":
        encoded = encoded.replace(
            f'"version":{value["version"]}', '"version":NaN', 1
        )
    elif corruption == "nested_value":
        value["status"] = {"value": "accepted"}
        encoded = json.dumps(value, separators=(",", ":"), sort_keys=True)
    elif corruption == "oversized_snapshot":
        encoded += " " * (32 * 1024 + 1)

    database.connection.execute(
        "UPDATE sandbox_calendar_effects SET event_json = ? WHERE operation_id = ?",
        (encoded, "accept:evidence"),
    )
    database.connection.commit()

    with pytest.raises(CalendarReconciliationEvidenceError, match="evidence lookup failed"):
        service.resolve_reconciliation("accept:evidence", completed=True)

    assert operations.get("accept:evidence").status == ExternalActionStatus.RECONCILIATION_REQUIRED
    assert service.get_event(source.event_id).status == ScheduleStatus.PROPOSED
    assert provider.effect_count("accept:evidence") == 1
    database.close()


@pytest.mark.parametrize(
    "corruption",
    ["missing_intent", "missing_attempt", "mismatched_fingerprint", "unknown_action", "action_status_mismatch"],
)
def test_calendar_effect_evidence_must_match_its_durable_intent_and_action(
    tmp_path, corruption
):
    database = SQLiteDatabase(str(tmp_path / "calendar.db"))
    service, provider, operations = _stack(
        database,
        lambda _key, _attempt: SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT,
    )
    source = _event()
    service.add_event(source)
    assert service.accept(
        "accept:evidence", source.event_id, human_approved=True
    ) is None

    if corruption == "missing_intent":
        database.connection.execute(
            "DELETE FROM sandbox_calendar_intents WHERE operation_id = ?",
            ("accept:evidence",),
        )
    elif corruption == "missing_attempt":
        database.connection.execute(
            "DELETE FROM sandbox_calendar_attempts WHERE operation_id = ?",
            ("accept:evidence",),
        )
    elif corruption == "mismatched_fingerprint":
        database.connection.execute(
            "UPDATE sandbox_calendar_intents SET fingerprint = ? WHERE operation_id = ?",
            ("0" * 64, "accept:evidence"),
        )
    elif corruption == "unknown_action":
        database.connection.execute(
            "UPDATE sandbox_calendar_effects SET action = ? WHERE operation_id = ?",
            ("calendar.accept", "accept:evidence"),
        )
    elif corruption == "action_status_mismatch":
        database.connection.execute(
            "UPDATE sandbox_calendar_effects SET action = ? WHERE operation_id = ?",
            ("decline", "accept:evidence"),
        )
    database.connection.commit()

    with pytest.raises(CalendarReconciliationEvidenceError, match="evidence lookup failed"):
        service.resolve_reconciliation("accept:evidence", completed=True)

    assert operations.get("accept:evidence").status == ExternalActionStatus.RECONCILIATION_REQUIRED
    assert service.get_event(source.event_id).status == ScheduleStatus.PROPOSED
    assert provider.effect_count("accept:evidence") == 1
    database.close()


@pytest.mark.parametrize(
    "corruption",
    ["missing_intent", "mismatched_fingerprint", "action_mismatch", "status_mismatch"],
)
def test_calendar_provider_replay_does_not_repair_or_replay_rebound_effect(
    tmp_path, corruption
):
    database = SQLiteDatabase(str(tmp_path / "calendar.db"))
    provider = SQLiteSandboxCalendarProvider(database)
    source = _event()
    provider.accept("accept:evidence", source)

    if corruption == "missing_intent":
        database.connection.execute(
            "DELETE FROM sandbox_calendar_intents WHERE operation_id = ?",
            ("accept:evidence",),
        )
    elif corruption == "mismatched_fingerprint":
        database.connection.execute(
            "UPDATE sandbox_calendar_intents SET fingerprint = ? WHERE operation_id = ?",
            ("0" * 64, "accept:evidence"),
        )
    elif corruption == "action_mismatch":
        database.connection.execute(
            "UPDATE sandbox_calendar_effects SET action = ? WHERE operation_id = ?",
            ("decline", "accept:evidence"),
        )
    elif corruption == "status_mismatch":
        row = database.connection.execute(
            "SELECT event_json FROM sandbox_calendar_effects WHERE operation_id = ?",
            ("accept:evidence",),
        ).fetchone()
        value = json.loads(row[0])
        value["status"] = "declined"
        database.connection.execute(
            "UPDATE sandbox_calendar_effects SET event_json = ? WHERE operation_id = ?",
            (json.dumps(value, separators=(",", ":"), sort_keys=True), "accept:evidence"),
        )
    database.connection.commit()

    with pytest.raises(ValueError, match="durable effect"):
        provider.accept("accept:evidence", source)

    assert provider.effect_count("accept:evidence") == 1
    assert provider.calls == [("accept", "accept:evidence")]
    assert database.connection.execute(
        "SELECT replays FROM sandbox_calendar_effects WHERE operation_id = ?",
        ("accept:evidence",),
    ).fetchone() == (0,)
    assert database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
        ("accept:evidence",),
    ).fetchone() == (1,)
    database.close()


def test_missing_calendar_effect_after_timeout_attempt_is_not_confirmed_absent(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "calendar.db"))
    service, provider, operations = _stack(
        database,
        lambda _key, _attempt: SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT,
    )
    source = _event()
    service.add_event(source)
    assert service.accept(
        "accept:evidence", source.event_id, human_approved=True
    ) is None
    database.connection.execute(
        "DELETE FROM sandbox_calendar_effects WHERE operation_id = ?",
        ("accept:evidence",),
    )
    database.connection.commit()

    with pytest.raises(CalendarReconciliationEvidenceError, match="evidence lookup failed"):
        service.resolve_reconciliation("accept:evidence", completed=False)

    assert operations.get("accept:evidence").status == ExternalActionStatus.RECONCILIATION_REQUIRED
    assert service.get_event(source.event_id).status == ScheduleStatus.PROPOSED
    assert provider.effect_count("accept:evidence") == 0
    assert database.connection.execute(
        "SELECT attempt_no, outcome FROM sandbox_calendar_attempts WHERE operation_id = ?",
        ("accept:evidence",),
    ).fetchall() == [(1, SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT.value)]
    database.close()


@pytest.mark.parametrize(
    "corruption",
    ["missing_intent", "missing_attempt", "effect_outcome_without_effect", "attempt_gap", "unknown_outcome"],
)
def test_calendar_absence_requires_consistent_durable_no_effect_attempt_history(
    tmp_path, corruption
):
    database = SQLiteDatabase(str(tmp_path / "calendar.db"))
    provider = SQLiteSandboxCalendarProvider(
        database,
        lambda _key, _attempt: SandboxCalendarOutcome.NO_EFFECT,
    )
    with pytest.raises(PreCalendarActionError, match="no calendar effect"):
        provider.accept("accept:evidence", _event())

    if corruption == "missing_intent":
        database.connection.execute(
            "DELETE FROM sandbox_calendar_intents WHERE operation_id = ?",
            ("accept:evidence",),
        )
    elif corruption == "missing_attempt":
        database.connection.execute(
            "DELETE FROM sandbox_calendar_attempts WHERE operation_id = ?",
            ("accept:evidence",),
        )
    elif corruption == "effect_outcome_without_effect":
        database.connection.execute(
            "UPDATE sandbox_calendar_attempts SET outcome = ? WHERE operation_id = ?",
            (SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT.value, "accept:evidence"),
        )
    elif corruption == "attempt_gap":
        database.connection.execute(
            "UPDATE sandbox_calendar_attempts SET attempt_no = 2 WHERE operation_id = ?",
            ("accept:evidence",),
        )
    elif corruption == "unknown_outcome":
        database.connection.execute(
            "UPDATE sandbox_calendar_attempts SET outcome = ? WHERE operation_id = ?",
            ("unknown", "accept:evidence"),
        )
    database.connection.commit()

    with pytest.raises(ValueError, match="durable"):
        provider.verify_calendar_action("accept:evidence")
    database.close()
