"""Cross-operation and cross-process calendar effect uniqueness regressions."""

from __future__ import annotations

import multiprocessing
import os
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
    SandboxCalendarOutcome,
    SQLiteSandboxCalendarProvider,
)


def _event(
    *,
    status: ScheduleStatus = ScheduleStatus.PROPOSED,
    version: int = 1,
) -> ScheduleEvent:
    start = datetime(2026, 11, 20, 17, 0, tzinfo=timezone.utc)
    return ScheduleEvent(
        event_id="calendar-single-effect",
        candidate_id="candidate-single-effect",
        employer_name="Sandbox GmbH",
        event_type=ScheduleEventType.INTERVIEW,
        location="Sandbox video room",
        start_at=start,
        end_at=start + timedelta(hours=1),
        timezone_name="Europe/Berlin",
        status=status,
        provider_event_id=None,
        application_id="application-single-effect",
        version=version,
        created_at=datetime(2026, 11, 19, tzinfo=timezone.utc),
        updated_at=datetime(2026, 11, 19, tzinfo=timezone.utc),
    )


def _legacy_effect_schema(database: SQLiteDatabase, rows: tuple[tuple[str, str, ScheduleEvent], ...]) -> None:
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
    for operation_id, action, event in rows:
        connection.execute(
            "INSERT INTO sandbox_calendar_effects "
            "(operation_id, fingerprint, action, event_json) VALUES (?, ?, ?, ?)",
            (
                operation_id,
                "legacy-fingerprint-" + operation_id,
                action,
                SQLiteSandboxCalendarProvider._encode_event(event),
            ),
        )
    connection.commit()


def test_new_operation_id_cannot_repeat_an_effect_for_the_same_event_version(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "calendar-version-unique.sqlite"))
    plan_calls: list[tuple[str, int]] = []
    provider = SQLiteSandboxCalendarProvider(
        database,
        lambda key, attempt: plan_calls.append((key, attempt))
        or SandboxCalendarOutcome.SUCCESS,
    )
    source = _event()

    delivered = provider.accept("accept:first", source)
    assert provider.accept("accept:first", source) == delivered
    assert database.connection.execute(
        "SELECT replays FROM sandbox_calendar_effects WHERE operation_id = ?",
        ("accept:first",),
    ).fetchone() == (1,)

    with pytest.raises(PreCalendarActionError, match="already has a committed action effect"):
        provider.accept("accept:second", source)

    assert database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_calendar_intents WHERE operation_id = ?",
        ("accept:second",),
    ).fetchone() == (0,)
    assert database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
        ("accept:second",),
    ).fetchone() == (0,)
    assert database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_calendar_effects WHERE event_id = ?",
        (source.event_id,),
    ).fetchone() == (1,)
    assert plan_calls == [("accept:first", 1)]
    assert provider.calls == [("accept", "accept:first")]
    assert not database.connection.in_transaction

    next_source = replace(
        source,
        status=ScheduleStatus.ACCEPTED,
        version=2,
        provider_event_id=delivered.provider_event_id,
    )
    target = source.start_at + timedelta(days=1)
    rescheduled = provider.reschedule(
        "reschedule:version-two",
        next_source,
        target,
        target + timedelta(hours=1),
        "Europe/Berlin",
    )
    assert rescheduled.status == ScheduleStatus.RESCHEDULE_REQUESTED
    assert database.connection.execute(
        "SELECT event_id, source_version FROM sandbox_calendar_effects "
        "WHERE operation_id = ?",
        ("reschedule:version-two",),
    ).fetchone() == (source.event_id, 2)
    assert plan_calls == [("accept:first", 1), ("reschedule:version-two", 1)]
    database.close()


def test_a_different_action_cannot_consume_the_same_event_version_twice(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "calendar-action-unique.sqlite"))
    provider = SQLiteSandboxCalendarProvider(database)
    source = _event()
    provider.accept("accept:first", source)

    with pytest.raises(PreCalendarActionError, match="already has a committed action effect"):
        provider.decline("decline:second", source)

    assert database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_calendar_intents WHERE operation_id = ?",
        ("decline:second",),
    ).fetchone() == (0,)
    assert database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
        ("decline:second",),
    ).fetchone() == (0,)
    assert provider.calls == [("accept", "accept:first")]
    assert not database.connection.in_transaction
    database.close()


def _accept_in_process(
    path,
    operation_id,
    source,
    hold_plan,
    plan_entered,
    release_plan,
    begin_attempted,
    plan_called,
    results,
):
    database = SQLiteDatabase(str(path))

    def plan(_key, _attempt):
        plan_called.set()
        if hold_plan:
            plan_entered.set()
            if not release_plan.wait(timeout=15):
                raise TimeoutError("The test did not release the first calendar provider.")
        return SandboxCalendarOutcome.SUCCESS

    provider = SQLiteSandboxCalendarProvider(database, plan)
    if begin_attempted is not None:
        database.connection.set_trace_callback(
            lambda statement: (
                begin_attempted.set()
                if statement.strip().upper() == "BEGIN IMMEDIATE"
                else None
            )
        )
    try:
        delivered = provider.accept(operation_id, source)
        results.put(
            (
                os.getpid(),
                operation_id,
                "delivered",
                delivered.status.value,
                provider.calls.count(("accept", operation_id)),
            )
        )
    except PreCalendarActionError as exc:
        results.put(
            (
                os.getpid(),
                operation_id,
                "rejected",
                str(exc),
                provider.calls.count(("accept", operation_id)),
            )
        )
    except BaseException as exc:
        results.put(
            (
                os.getpid(),
                operation_id,
                "error",
                f"{type(exc).__name__}: {exc}",
                provider.calls.count(("accept", operation_id)),
            )
        )
        raise
    finally:
        database.close()


def test_different_operation_ids_share_one_calendar_effect_across_processes(tmp_path):
    path = tmp_path / "calendar-process-unique.sqlite"
    initialized = SQLiteDatabase(str(path))
    SQLiteSandboxCalendarProvider(initialized)
    initialized.close()

    context = multiprocessing.get_context("spawn")
    first_plan_entered = context.Event()
    release_first = context.Event()
    first_plan_called = context.Event()
    second_begin_attempted = context.Event()
    second_plan_called = context.Event()
    results = context.Queue()

    first = context.Process(
        target=_accept_in_process,
        args=(
            str(path),
            "accept:process-first",
            _event(),
            True,
            first_plan_entered,
            release_first,
            None,
            first_plan_called,
            results,
        ),
    )
    second = context.Process(
        target=_accept_in_process,
        args=(
            str(path),
            "accept:process-second",
            _event(),
            False,
            None,
            None,
            second_begin_attempted,
            second_plan_called,
            results,
        ),
    )
    processes = (first, second)

    try:
        first.start()
        assert first_plan_entered.wait(timeout=15), "first provider did not enter its outcome plan"
        second.start()
        assert second_begin_attempted.wait(timeout=10), "second process did not attempt the writer lock"
        assert second.is_alive(), "second process must wait while the first transaction is held"
        release_first.set()

        for process in processes:
            process.join(timeout=20)
            assert not process.is_alive(), "calendar provider worker did not exit"
            assert process.exitcode == 0

        outcomes = (results.get(timeout=5), results.get(timeout=5))
        by_operation = {item[1]: item for item in outcomes}
        first_result = by_operation["accept:process-first"]
        second_result = by_operation["accept:process-second"]
        assert first_result[0] != second_result[0]
        assert first_result[2:] == ("delivered", ScheduleStatus.ACCEPTED.value, 1)
        assert second_result[2] == "rejected"
        assert "already has a committed action effect" in second_result[3]
        assert second_result[4] == 0
        assert first_plan_called.is_set()
        assert not second_plan_called.is_set()
    finally:
        release_first.set()
        for process in processes:
            if process.pid is not None:
                if process.is_alive():
                    process.terminate()
                process.join(timeout=5)
        results.close()
        results.join_thread()

    observed = SQLiteDatabase.open_read_only(str(path))
    try:
        connection = observed.connection
        assert connection.execute(
            "SELECT COUNT(*) FROM sandbox_calendar_intents "
            "WHERE operation_id IN (?, ?)",
            ("accept:process-first", "accept:process-second"),
        ).fetchone() == (1,)
        assert connection.execute(
            "SELECT COUNT(*) FROM sandbox_calendar_attempts "
            "WHERE operation_id IN (?, ?)",
            ("accept:process-first", "accept:process-second"),
        ).fetchone() == (1,)
        assert connection.execute(
            "SELECT operation_id, event_id, source_version, replays "
            "FROM sandbox_calendar_effects WHERE event_id = ?",
            ("calendar-single-effect",),
        ).fetchall() == [
            ("accept:process-first", "calendar-single-effect", 1, 0)
        ]
    finally:
        observed.close()


def test_legacy_calendar_effects_are_backfilled_before_enforcing_uniqueness(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "calendar-legacy.sqlite"))
    source = _event()
    delivered = replace(
        source,
        status=ScheduleStatus.ACCEPTED,
        provider_event_id=f"fake-{source.event_id}",
    )
    _legacy_effect_schema(database, (("accept:legacy", "accept", delivered),))

    provider = SQLiteSandboxCalendarProvider(database)
    assert database.connection.execute(
        "SELECT event_id, source_version FROM sandbox_calendar_effects "
        "WHERE operation_id = ?",
        ("accept:legacy",),
    ).fetchone() == (source.event_id, source.version)

    with pytest.raises(PreCalendarActionError, match="already has a committed action effect"):
        provider.decline("decline:legacy-duplicate", source)
    assert database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_calendar_intents WHERE operation_id = ?",
        ("decline:legacy-duplicate",),
    ).fetchone() == (0,)
    assert not database.connection.in_transaction
    database.close()


def test_legacy_duplicate_event_versions_fail_closed_during_provider_startup(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "calendar-legacy-duplicates.sqlite"))
    source = _event()
    accepted = replace(
        source,
        status=ScheduleStatus.ACCEPTED,
        provider_event_id=f"fake-{source.event_id}",
    )
    declined = replace(
        source,
        status=ScheduleStatus.DECLINED,
        provider_event_id=f"fake-{source.event_id}",
    )
    _legacy_effect_schema(
        database,
        (
            ("accept:legacy", "accept", accepted),
            ("decline:legacy", "decline", declined),
        ),
    )

    with pytest.raises(
        PreCalendarActionError,
        match="duplicate source event versions",
    ):
        SQLiteSandboxCalendarProvider(database)
    assert not database.connection.in_transaction
    database.close()
