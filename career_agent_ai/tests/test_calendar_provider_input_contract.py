"""SQLite sandbox calendar provider input-boundary regressions."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from career_agent_ai.application.scheduling import (
    PreCalendarActionError,
    ScheduleEvent,
    ScheduleEventType,
    ScheduleStatus,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_sandbox_calendar_provider import (
    SQLiteSandboxCalendarProvider,
)


def _event(
    *,
    status: ScheduleStatus = ScheduleStatus.PROPOSED,
    version: int = 1,
) -> ScheduleEvent:
    start = datetime(2026, 11, 20, 17, 0, tzinfo=timezone.utc)
    return ScheduleEvent(
        event_id="calendar-input-event",
        candidate_id="candidate-input",
        employer_name="Sandbox GmbH",
        event_type=ScheduleEventType.INTERVIEW,
        location="Sandbox video room",
        start_at=start,
        end_at=start + timedelta(hours=1),
        timezone_name="Europe/Berlin",
        status=status,
        application_id="application-input",
        version=version,
        created_at=datetime(2026, 11, 19, tzinfo=timezone.utc),
        updated_at=datetime(2026, 11, 19, tzinfo=timezone.utc),
    )


def _durable_counts(database: SQLiteDatabase, operation_id: str) -> tuple[int, int, int]:
    return tuple(
        database.connection.execute(
            f"SELECT COUNT(*) FROM {table} WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()[0]
        for table in (
            "sandbox_calendar_intents",
            "sandbox_calendar_attempts",
            "sandbox_calendar_effects",
        )
    )


@pytest.mark.parametrize(
    ("action", "source_status"),
    [
        ("accept", ScheduleStatus.DECLINED),
        ("accept", ScheduleStatus.CANCELLED),
        ("decline", ScheduleStatus.ACCEPTED),
        ("decline", ScheduleStatus.DECLINED),
        ("reschedule", ScheduleStatus.DECLINED),
        ("reschedule", ScheduleStatus.CANCELLED),
    ],
)
def test_provider_rejects_illegal_source_status_before_any_durable_write(
    tmp_path, action, source_status
):
    database = SQLiteDatabase(str(tmp_path / "calendar-input.db"))
    provider = SQLiteSandboxCalendarProvider(database)
    event = _event(status=source_status)
    operation_id = f"{action}:invalid-source"

    with pytest.raises(PreCalendarActionError, match="source state"):
        if action == "accept":
            provider.accept(operation_id, event)
        elif action == "decline":
            provider.decline(operation_id, event)
        else:
            target = event.start_at + timedelta(days=1)
            provider.reschedule(
                operation_id,
                event,
                target,
                target + timedelta(hours=1),
                "Europe/Berlin",
            )

    assert _durable_counts(database, operation_id) == (0, 0, 0)
    assert provider.calls == []
    assert not database.connection.in_transaction
    database.close()


def test_provider_rejects_event_version_without_sqlite_transition_headroom(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "calendar-input.db"))
    provider = SQLiteSandboxCalendarProvider(database)
    event = _event(version=(1 << 63) - 1)

    with pytest.raises(PreCalendarActionError, match="version"):
        provider.accept("accept:version-limit", event)

    assert _durable_counts(database, "accept:version-limit") == (0, 0, 0)
    assert provider.calls == []
    assert not database.connection.in_transaction
    database.close()


def test_provider_rejects_forged_action_result_before_any_durable_write(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "calendar-input.db"))
    provider = SQLiteSandboxCalendarProvider(database)
    source = _event()
    forged = replace(
        source,
        status=ScheduleStatus.DECLINED,
        provider_event_id=f"fake-{source.event_id}",
    )

    with pytest.raises(PreCalendarActionError, match="action status"):
        provider._deliver(
            "accept",
            "accept:forged-result",
            forged,
            source_event=source,
        )

    assert _durable_counts(database, "accept:forged-result") == (0, 0, 0)
    assert provider.calls == []
    assert not database.connection.in_transaction
    database.close()


def test_provider_binds_reschedule_effect_to_exact_target_slot_before_writing(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "calendar-input.db"))
    provider = SQLiteSandboxCalendarProvider(database)
    source = _event()
    delivered_start = source.start_at + timedelta(days=1)
    requested_start = source.start_at + timedelta(days=2)
    delivered = replace(
        source,
        status=ScheduleStatus.RESCHEDULE_REQUESTED,
        start_at=delivered_start,
        end_at=delivered_start + timedelta(hours=1),
        provider_event_id=f"fake-{source.event_id}",
    )

    with pytest.raises(PreCalendarActionError, match="requested reschedule slot"):
        provider._deliver(
            "reschedule",
            "reschedule:wrong-slot",
            delivered,
            source_event=source,
            intent_arguments=(
                requested_start.isoformat(),
                (requested_start + timedelta(hours=1)).isoformat(),
                "Europe/Berlin",
            ),
        )

    assert _durable_counts(database, "reschedule:wrong-slot") == (0, 0, 0)
    assert provider.calls == []
    assert not database.connection.in_transaction
    database.close()


def test_provider_rejects_noncanonical_operation_id_before_any_durable_write(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "calendar-input.db"))
    provider = SQLiteSandboxCalendarProvider(database)

    with pytest.raises(PreCalendarActionError, match="operation identifier"):
        provider.accept("invalid operation id", _event())

    assert _durable_counts(database, "invalid operation id") == (0, 0, 0)
    assert provider.calls == []
    assert not database.connection.in_transaction
    database.close()
