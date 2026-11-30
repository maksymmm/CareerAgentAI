from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
import multiprocessing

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
from career_agent_ai_test_support.calendar_evidence import (
    accept_with_uncommitted_effect_process as _accept_with_uncommitted_effect_process,
    verify_calendar_action_process as _verify_calendar_action_process,
)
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



def test_cross_process_calendar_evidence_waits_for_uncommitted_effect(tmp_path):
    path = str(tmp_path / "calendar-cross-process.db")
    initialized = SQLiteDatabase(path)
    SQLiteSandboxCalendarProvider(initialized)
    initialized.close()

    context = multiprocessing.get_context("spawn")
    verifier_ready = context.Event()
    writer_ready = context.Event()
    start_verifier = context.Event()
    start_writer = context.Event()
    effect_inserted = context.Event()
    release_writer = context.Event()
    verifier_begin_attempted = context.Event()
    writer_receiver, writer_sender = context.Pipe(duplex=False)
    verifier_receiver, verifier_sender = context.Pipe(duplex=False)
    operation_id = "accept:cross-process-calendar-evidence"

    verifier = context.Process(
        target=_verify_calendar_action_process,
        args=(
            path,
            verifier_ready,
            start_verifier,
            verifier_begin_attempted,
            verifier_sender,
            operation_id,
        ),
    )
    writer = context.Process(
        target=_accept_with_uncommitted_effect_process,
        args=(
            path,
            writer_ready,
            start_writer,
            effect_inserted,
            release_writer,
            writer_sender,
            operation_id,
        ),
    )
    processes = (verifier, writer)
    writer_result = None
    verifier_result = None

    try:
        verifier.start()
        verifier_sender.close()
        assert verifier_ready.wait(timeout=20), "verifier process did not initialize"

        writer.start()
        writer_sender.close()
        assert writer_ready.wait(timeout=20), "writer process did not initialize"

        start_writer.set()
        assert effect_inserted.wait(timeout=20), (
            "writer did not pause after inserting its uncommitted calendar effect"
        )

        start_verifier.set()
        assert verifier_begin_attempted.wait(timeout=10), (
            "evidence verification did not attempt BEGIN IMMEDIATE"
        )
        assert not verifier_receiver.poll(0.25), (
            "calendar evidence must not return while the provider effect is uncommitted"
        )
        assert writer.is_alive(), "writer must still hold its transaction before release"
        assert verifier.is_alive(), "verifier must remain blocked before the writer commits"

        release_writer.set()
        assert writer_receiver.poll(30), "calendar writer did not report its result"
        writer_result = writer_receiver.recv()
        assert verifier_receiver.poll(30), "calendar verifier did not report its result"
        verifier_result = verifier_receiver.recv()

        for process in processes:
            process.join(timeout=15)
            assert not process.is_alive(), "calendar evidence worker did not exit"
            assert process.exitcode == 0
    finally:
        release_writer.set()
        for process in processes:
            if process.is_alive():
                process.terminate()
                process.join(timeout=5)
        writer_receiver.close()
        verifier_receiver.close()

    assert "error" not in writer_result, writer_result
    assert "error" not in verifier_result, verifier_result
    assert writer_result["pid"] != verifier_result["pid"]
    assert writer_result["is_dry_run"] is True
    assert writer_result["status"] == ScheduleStatus.ACCEPTED.value
    assert writer_result["provider_event_id"] == "fake-interview-cross-process"

    assert verifier_result == {
        "pid": verifier_result["pid"],
        "state": CalendarEvidenceState.PRESENT.value,
        "is_dry_run": True,
        "event_id": "interview-cross-process",
        "candidate_id": "candidate-1",
        "employer_name": "Sandbox GmbH",
        "location": "Sandbox video room",
        "start_at": "2026-11-20T17:00:00+00:00",
        "application_id": "application-1",
        "status": ScheduleStatus.ACCEPTED.value,
        "provider_event_id": "fake-interview-cross-process",
        "version": 1,
    }

    restarted = SQLiteDatabase(path)
    try:
        provider = SQLiteSandboxCalendarProvider(restarted)
        evidence = provider.verify_calendar_action(operation_id)
        assert evidence.state == CalendarEvidenceState.PRESENT
        assert evidence.event is not None
        assert evidence.event.status == ScheduleStatus.ACCEPTED
        assert evidence.event.provider_event_id == "fake-interview-cross-process"
        assert evidence.event.candidate_id == "candidate-1"
        assert evidence.event.employer_name == "Sandbox GmbH"
        assert evidence.event.location == "Sandbox video room"
        assert evidence.event.application_id == "application-1"
        assert evidence.event.start_at.isoformat() == "2026-11-20T17:00:00+00:00"
        assert provider.effect_count(operation_id) == 1

        attempts = restarted.connection.execute(
            "SELECT outcome FROM sandbox_calendar_attempts "
            "WHERE operation_id = ? ORDER BY attempt_no",
            (operation_id,),
        ).fetchall()
        assert attempts == [(SandboxCalendarOutcome.SUCCESS.value,)]
        effect = restarted.connection.execute(
            "SELECT action, replays FROM sandbox_calendar_effects "
            "WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
        assert effect == ("accept", 0)
    finally:
        restarted.close()
