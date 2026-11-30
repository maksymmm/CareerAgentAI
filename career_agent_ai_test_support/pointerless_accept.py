"""Out-of-package test support for multi-process candidate workflow regressions."""

from datetime import datetime, timedelta, timezone
import os

from career_agent_ai.application.external_actions import ExternalActionService
from career_agent_ai.application.runtime.composition import RuntimeCandidateApp
from career_agent_ai.application.external_actions.external_action_operation import (
    ExternalActionOperation,
    ExternalActionStatus,
)
from career_agent_ai.application.scheduling.scheduling_service import SchedulingService
from career_agent_ai.application.scheduling.models import (
    ScheduleEvent,
    ScheduleEventType,
    ScheduleStatus,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_external_action_repository import (
    SQLiteExternalActionOperationRepository,
)
from career_agent_ai.application.storage.sqlite_scheduling_repository import (
    SQLiteSchedulingRepository,
)
from career_agent_ai.application.storage.sqlite_sandbox_calendar_provider import (
    SQLiteSandboxCalendarProvider,
)

_NOW = datetime(2026, 11, 29, 9, 0, tzinfo=timezone.utc)


def seed_pointerless_accept(
    path, *, owner: str = "candidate-1", event_id: str = "event-pointerless-accept"
):
    """Commit one sandbox accept effect while its terminal operation write fails."""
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
    event = ScheduleEvent(
        event_id=event_id,
        candidate_id=owner,
        employer_name="Sandbox Logistics",
        event_type=ScheduleEventType.INTERVIEW,
        location="Karlsruhe",
        start_at=_NOW + timedelta(days=2),
        end_at=_NOW + timedelta(days=2, hours=1),
        timezone_name="Europe/Berlin",
        status=ScheduleStatus.PROPOSED,
        created_at=_NOW,
        updated_at=_NOW,
    )
    scheduling.create(event)
    operation_id = f"sandbox-accept-{event_id}"
    database.connection.execute(
        """
        CREATE TRIGGER fail_pointerless_accept_success
        BEFORE UPDATE OF status ON external_action_operations
        WHEN NEW.action_type = 'calendar.accept'
          AND NEW.status = 'succeeded'
        BEGIN
            SELECT RAISE(ABORT, 'simulated terminal success write failure');
        END
        """
    )
    database.connection.commit()

    assert service.accept(operation_id, event_id, human_approved=True) is None
    operation = operations.get(operation_id)
    accepted = scheduling.get(event_id)
    assert operation is not None
    assert operation.status == ExternalActionStatus.RECONCILIATION_REQUIRED
    assert accepted is not None
    assert accepted.status == ScheduleStatus.ACCEPTED
    assert accepted.version == 2
    assert accepted.provider_event_id is not None
    assert scheduling.get_active_action_operation_id(event_id, owner) is None
    assert provider.effect_count(operation_id) == 1
    attempts = database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
        (operation_id,),
    ).fetchone()[0]
    assert attempts == 1

    database.connection.execute("DROP TRIGGER fail_pointerless_accept_success")
    database.connection.commit()
    database.close()
    return operation_id


def pointerless_accept_writer_process(database_path, result_connection):
    """Create the ambiguous accept in one OS process, then exit."""
    try:
        operation_id = seed_pointerless_accept(
            database_path, event_id="event-pointerless-cross-process"
        )
        database = SQLiteDatabase(database_path)
        try:
            operation = SQLiteExternalActionOperationRepository(database).get(operation_id)
            event = SQLiteSchedulingRepository(database).get(
                "event-pointerless-cross-process"
            )
            attempts = database.connection.execute(
                "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()[0]
            effect = database.connection.execute(
                "SELECT COUNT(*), COALESCE(MAX(replays), 0) "
                "FROM sandbox_calendar_effects WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()
            result_connection.send(
                {
                    "pid": os.getpid(),
                    "operation_status": operation.status.value,
                    "event_status": event.status.value,
                    "event_version": event.version,
                    "active_pointer": SQLiteSchedulingRepository(
                        database
                    ).get_active_action_operation_id(
                        "event-pointerless-cross-process", "candidate-1"
                    ),
                    "attempts": attempts,
                    "effects": effect[0],
                    "replays": effect[1],
                }
            )
        finally:
            database.close()
    except BaseException as exc:
        result_connection.send({"error": f"{type(exc).__name__}: {exc}"})
        raise
    finally:
        result_connection.close()


def pointerless_accept_reconcile_process(database_path, result_connection):
    """Open a fresh runtime in another OS process and reconcile without replay."""
    try:
        runtime = RuntimeCandidateApp(
            database_path=database_path, jobs=(), resolve_bearer=lambda _: None
        )
        try:
            page = runtime.list_schedule_actions(user_id="candidate-1")
            if len(page["items"]) != 1:
                raise AssertionError(
                    f"expected one pointerless recovery item, got {len(page['items'])}"
                )
            item = page["items"][0]
            runtime.resolve_schedule_action_reconciliation(
                item["event"]["event_id"],
                user_id="candidate-1",
                action_kind="accept",
                source_state_version=item["source_state_version"],
                action_fingerprint=item["action_fingerprint"],
            )
        finally:
            runtime.close()

        database = SQLiteDatabase(database_path)
        try:
            operation = SQLiteExternalActionOperationRepository(database).get(
                "sandbox-accept-event-pointerless-cross-process"
            )
            event = SQLiteSchedulingRepository(database).get(
                "event-pointerless-cross-process"
            )
            attempts = database.connection.execute(
                "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
                (operation.operation_id,),
            ).fetchone()[0]
            effect = database.connection.execute(
                "SELECT COUNT(*), COALESCE(MAX(replays), 0) "
                "FROM sandbox_calendar_effects WHERE operation_id = ?",
                (operation.operation_id,),
            ).fetchone()
            result_connection.send(
                {
                    "pid": os.getpid(),
                    "item_count": len(page["items"]),
                    "source_state_version": item["source_state_version"],
                    "operation_status": operation.status.value,
                    "event_status": event.status.value,
                    "event_version": event.version,
                    "active_pointer": SQLiteSchedulingRepository(
                        database
                    ).get_active_action_operation_id(
                        "event-pointerless-cross-process", "candidate-1"
                    ),
                    "attempts": attempts,
                    "effects": effect[0],
                    "replays": effect[1],
                    "result_status": "succeeded",
                }
            )
        finally:
            database.close()
    except BaseException as exc:
        result_connection.send({"error": f"{type(exc).__name__}: {exc}"})
        raise
    finally:
        result_connection.close()


def pointerless_accept_advance_event_process(database_path, result_connection):
    """Advance the accepted event in a separate process after a stale snapshot was read."""
    try:
        database = SQLiteDatabase(database_path)
        try:
            cursor = database.connection.execute(
                """
                UPDATE scheduling_events
                SET version = version + 1,
                    location = ?,
                    updated_at = ?
                WHERE event_id = ?
                  AND candidate_id = ?
                  AND status = 'accepted'
                  AND version = 2
                  AND active_action_operation_id IS NULL
                """,
                (
                    "Concurrent schedule update",
                    datetime.now(timezone.utc).isoformat(),
                    "event-pointerless-cross-process-stale",
                    "candidate-1",
                ),
            )
            database.connection.commit()
            if cursor.rowcount != 1:
                raise AssertionError(
                    "expected one source-version-bound concurrent event mutation"
                )
            event_id = "event-pointerless-cross-process-stale"
            event = SQLiteSchedulingRepository(database).get(event_id)
            operation_id = f"sandbox-accept-{event_id}"
            operation = SQLiteExternalActionOperationRepository(database).get(
                operation_id
            )
            if event is None or operation is None:
                raise AssertionError("concurrent mutation lost durable scheduling state")
            attempts = database.connection.execute(
                "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()[0]
            effect = database.connection.execute(
                "SELECT COUNT(*), COALESCE(MAX(replays), 0) "
                "FROM sandbox_calendar_effects WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()
            result_connection.send(
                {
                    "pid": os.getpid(),
                    "operation_status": operation.status.value,
                    "event_status": event.status.value,
                    "event_version": event.version,
                    "event_location": event.location,
                    "active_pointer": SQLiteSchedulingRepository(
                        database
                    ).get_active_action_operation_id(event_id, "candidate-1"),
                    "attempts": attempts,
                    "effects": effect[0],
                    "replays": effect[1],
                }
            )
        finally:
            database.close()
    except BaseException as exc:
        result_connection.send({"error": f"{type(exc).__name__}: {exc}"})
        raise
    finally:
        result_connection.close()
