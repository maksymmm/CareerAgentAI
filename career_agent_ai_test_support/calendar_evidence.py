"""Spawn-safe workers for cross-process calendar evidence regressions."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

from career_agent_ai.application.scheduling.models import (
    ScheduleEvent,
    ScheduleEventType,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_sandbox_calendar_provider import (
    SQLiteSandboxCalendarProvider,
)


def _event() -> ScheduleEvent:
    start = datetime(2026, 11, 20, 17, 0, tzinfo=timezone.utc)
    return ScheduleEvent(
        event_id="interview-cross-process",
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


def accept_with_uncommitted_effect_process(
    database_path,
    ready_event,
    start_event,
    effect_inserted_event,
    release_event,
    result_connection,
    operation_id,
):
    """Pause inside an AFTER INSERT trigger before the calendar effect commits."""
    database = None
    try:
        database = SQLiteDatabase(str(database_path))
        provider = SQLiteSandboxCalendarProvider(database)

        def pause_before_commit():
            effect_inserted_event.set()
            if not release_event.wait(timeout=30):
                raise TimeoutError("calendar writer was not released")
            return 0

        database.connection.create_function(
            "pause_calendar_effect_commit", 0, pause_before_commit
        )
        database.connection.execute(
            "CREATE TRIGGER pause_calendar_effect_insert "
            "AFTER INSERT ON sandbox_calendar_effects "
            "BEGIN SELECT pause_calendar_effect_commit(); END"
        )
        database.connection.commit()
        ready_event.set()
        if not start_event.wait(timeout=20):
            raise TimeoutError("calendar writer was not started")

        delivered = provider.accept(operation_id, _event())
        result_connection.send(
            {
                "pid": os.getpid(),
                "is_dry_run": provider.is_dry_run,
                "status": delivered.status.value,
                "provider_event_id": delivered.provider_event_id,
            }
        )
    except BaseException as exc:
        result_connection.send({"error": f"{type(exc).__name__}: {exc}"})
        raise
    finally:
        if database is not None:
            database.close()
        result_connection.close()


def verify_calendar_action_process(
    database_path,
    ready_event,
    start_event,
    begin_attempted_event,
    result_connection,
    operation_id,
):
    """Verify calendar evidence from an independent SQLite connection."""
    database = None
    try:
        database = SQLiteDatabase(str(database_path))
        provider = SQLiteSandboxCalendarProvider(database)
        database.connection.execute("PRAGMA busy_timeout = 15000")

        def trace(statement):
            if statement.strip().upper().startswith("BEGIN IMMEDIATE"):
                begin_attempted_event.set()

        database.connection.set_trace_callback(trace)
        ready_event.set()
        if not start_event.wait(timeout=20):
            raise TimeoutError("calendar verifier was not started")

        evidence = provider.verify_calendar_action(operation_id)
        event = evidence.event
        result_connection.send(
            {
                "pid": os.getpid(),
                "is_dry_run": provider.is_dry_run,
                "state": evidence.state.value,
                "event_id": None if event is None else event.event_id,
                "candidate_id": None if event is None else event.candidate_id,
                "employer_name": None if event is None else event.employer_name,
                "location": None if event is None else event.location,
                "start_at": None if event is None else event.start_at.isoformat(),
                "application_id": None if event is None else event.application_id,
                "status": None if event is None else event.status.value,
                "provider_event_id": None if event is None else event.provider_event_id,
                "version": None if event is None else event.version,
            }
        )
    except BaseException as exc:
        result_connection.send({"error": f"{type(exc).__name__}: {exc}"})
        raise
    finally:
        if database is not None:
            database.close()
        result_connection.close()
