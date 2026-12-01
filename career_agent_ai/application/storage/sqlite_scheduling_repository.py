"""SQLite persistence for scheduling events."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Sequence

from career_agent_ai.application.scheduling.models import (
    ScheduleEvent,
    ScheduleEventType,
    ScheduleStatus,
    normalize_aware_datetime,
    validate_provider_identifier,
    validate_schedule_identifier,
)
from career_agent_ai.application.scheduling.scheduling_repository import (
    SchedulingConflictError,
    SchedulingOperationConflict,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase


class SQLiteSchedulingRepository:
    """Restart-safe, concurrency-aware scheduling persistence."""

    def __init__(self, database: SQLiteDatabase) -> None:
        self._database = database
        self._create_schema()

    def create(self, event: ScheduleEvent) -> ScheduleEvent:
        """Insert one event idempotently while rejecting duplicate provider identity."""
        try:
            self._database.connection.execute(
                """
                INSERT INTO scheduling_events (
                    event_id, candidate_id, employer_name, event_type, location,
                    start_at, start_epoch_us, end_at, end_epoch_us, timezone_name,
                    status, provider_event_id, application_id, version,
                    active_action_operation_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
                """,
                self._insert_values(event),
            )
            self._database.connection.commit()
            return event
        except sqlite3.IntegrityError as exc:
            self._database.connection.rollback()
            cause = exc
        existing = self.get(event.event_id)
        if existing is not None and existing == event:
            return existing
        raise SchedulingConflictError(
            "Scheduling event identity is already bound to different data."
        ) from cause

    def get(self, event_id: str) -> ScheduleEvent | None:
        """Return one validated persisted event by stable identifier."""
        normalized = validate_schedule_identifier(event_id, "event_id")
        row = self._database.connection.execute(
            """
            SELECT event_id, candidate_id, employer_name, event_type, location,
                   start_at, start_epoch_us, end_at, end_epoch_us, timezone_name,
                   status, provider_event_id, application_id, version,
                   created_at, updated_at
            FROM scheduling_events WHERE event_id = ?
            """,
            (normalized,),
        ).fetchone()
        if row is None:
            return None
        return self._event_from_row(row)

    def list_candidate(self, candidate_id: str) -> tuple[ScheduleEvent, ...]:
        """Return a candidate's events in exact chronological order."""
        normalized = validate_schedule_identifier(candidate_id, "candidate_id")
        rows = self._database.connection.execute(
            """
            SELECT event_id FROM scheduling_events
            WHERE candidate_id = ?
            ORDER BY start_epoch_us, event_id
            """,
            (normalized,),
        ).fetchall()
        events = tuple(self.get(row[0]) for row in rows)
        if any(event is None for event in events):
            raise ValueError("Scheduling events changed while being read.")
        return tuple(event for event in events if event is not None)

    def find_conflicts(
        self,
        candidate_id: str,
        start_at: datetime,
        end_at: datetime | None,
        *,
        exclude_event_id: str | None = None,
    ) -> tuple[ScheduleEvent, ...]:
        """Return non-terminal persisted events overlapping the requested slot."""
        start = normalize_aware_datetime(start_at, "start_at")
        end = None if end_at is None else normalize_aware_datetime(end_at, "end_at")
        if end is not None and end <= start:
            raise ValueError("end_at must be later than start_at.")
        excluded = (
            None
            if exclude_event_id is None
            else validate_schedule_identifier(exclude_event_id, "exclude_event_id")
        )
        conflicts = [
            event
            for event in self.list_candidate(candidate_id)
            if event.event_id != excluded
            and event.status not in {ScheduleStatus.DECLINED, ScheduleStatus.CANCELLED}
            and self._overlaps(event.start_at, event.end_at, start, end)
        ]
        return tuple(conflicts)

    def claim_action(
        self,
        event_id: str,
        operation_id: str,
        allowed_statuses: Sequence[ScheduleStatus],
        *,
        expected_version: int,
        reservation_start: datetime | None = None,
        reservation_end: datetime | None = None,
        enforce_conflicts: bool = False,
    ) -> ScheduleEvent:
        """Atomically claim the expected event version and reserve a target slot."""
        event_id = validate_schedule_identifier(event_id, "event_id")
        if not isinstance(expected_version, int) or isinstance(expected_version, bool) or expected_version < 1:
            raise ValueError("expected_version must be a positive integer.")
        operation_id = validate_schedule_identifier(operation_id, "operation_id")
        statuses = tuple(allowed_statuses)
        if not statuses or any(not isinstance(status, ScheduleStatus) for status in statuses):
            raise ValueError("allowed_statuses must contain ScheduleStatus values.")
        if enforce_conflicts and reservation_start is None:
            raise ValueError("A conflict-enforced action requires reservation_start.")
        reserved_start_us = (
            None
            if reservation_start is None
            else self._epoch_microseconds(reservation_start)
        )
        reserved_end_us = (
            None if reservation_end is None else self._epoch_microseconds(reservation_end)
        )
        if (
            reserved_start_us is not None
            and reserved_end_us is not None
            and reserved_end_us <= reserved_start_us
        ):
            raise ValueError("reservation_end must be later than reservation_start.")

        connection = self._database.connection
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """
                SELECT event_id, candidate_id, employer_name, event_type, location,
                       start_at, start_epoch_us, end_at, end_epoch_us, timezone_name,
                       status, provider_event_id, application_id, version,
                       created_at, updated_at, active_action_operation_id
                FROM scheduling_events WHERE event_id = ?
                """,
                (event_id,),
            ).fetchone()
            if row is None:
                raise SchedulingOperationConflict("Scheduling event no longer exists.")
            claimed_event = self._event_from_row(row[:16])
            candidate_id = claimed_event.candidate_id
            current_status = claimed_event.status
            current_version = claimed_event.version
            active_operation = row[16]
            if current_version != expected_version:
                raise SchedulingOperationConflict(
                    "Prepared scheduling intent is stale for the current event version."
                )
            if current_status not in statuses:
                raise SchedulingOperationConflict(
                    "Event is not claimable in its current state."
                )
            if active_operation not in (None, operation_id):
                raise SchedulingOperationConflict(
                    "Event is already owned by another scheduling operation."
                )

            if enforce_conflicts and reserved_start_us is not None:
                others = connection.execute(
                    """
                    SELECT event_id, status, start_epoch_us, end_epoch_us,
                           reservation_start_epoch_us, reservation_end_epoch_us
                    FROM scheduling_events
                    WHERE candidate_id = ? AND event_id <> ?
                      AND (
                        status IN ('accepted', 'reschedule_requested')
                        OR reservation_start_epoch_us IS NOT NULL
                      )
                    """,
                    (candidate_id, event_id),
                ).fetchall()
                for other in others:
                    slots: list[tuple[int, int | None]] = []
                    if other[1] in {
                        ScheduleStatus.ACCEPTED.value,
                        ScheduleStatus.RESCHEDULE_REQUESTED.value,
                    }:
                        slots.append((other[2], other[3]))
                    if other[4] is not None:
                        slots.append((other[4], other[5]))
                    if any(
                        self._overlaps_epoch(
                            reserved_start_us,
                            reserved_end_us,
                            other_start,
                            other_end,
                        )
                        for other_start, other_end in slots
                    ):
                        raise SchedulingConflictError(
                            "Target slot conflicts with a committed or reserved event."
                        )

            cursor = connection.execute(
                """
                UPDATE scheduling_events
                SET active_action_operation_id = ?,
                    reservation_start_epoch_us = ?,
                    reservation_end_epoch_us = ?
                WHERE event_id = ? AND version = ?
                  AND (
                    active_action_operation_id IS NULL
                    OR active_action_operation_id = ?
                  )
                """,
                (
                    operation_id,
                    reserved_start_us if enforce_conflicts else None,
                    reserved_end_us if enforce_conflicts else None,
                    event_id,
                    expected_version,
                    operation_id,
                ),
            )
            if cursor.rowcount != 1:
                raise SchedulingOperationConflict(
                    "Event lost its scheduling action claim."
                )
            connection.commit()
        except sqlite3.IntegrityError as exc:
            if connection.in_transaction:
                connection.rollback()
            raise SchedulingOperationConflict(
                "Scheduling operation is already bound to another event."
            ) from exc
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise

        return claimed_event

    def release_action(self, event_id: str, operation_id: str) -> None:
        """Release a durable claim after a definite pre-provider failure."""
        event_id = validate_schedule_identifier(event_id, "event_id")
        operation_id = validate_schedule_identifier(operation_id, "operation_id")
        cursor = self._database.connection.execute(
            """
            UPDATE scheduling_events
            SET active_action_operation_id = NULL,
                reservation_start_epoch_us = NULL,
                reservation_end_epoch_us = NULL
            WHERE event_id = ? AND active_action_operation_id = ?
            """,
            (event_id, operation_id),
        )
        self._database.connection.commit()
        if cursor.rowcount != 1:
            raise SchedulingOperationConflict(
                "Scheduling action claim is no longer releasable."
            )

    def complete_action(
        self,
        event: ScheduleEvent,
        operation_id: str,
        *,
        expected_version: int,
    ) -> ScheduleEvent:
        """Persist a provider-confirmed transition using optimistic concurrency."""
        operation_id = validate_schedule_identifier(operation_id, "operation_id")
        if event.version != expected_version + 1:
            raise ValueError("Completed event must advance version exactly once.")
        current = self.get(event.event_id)
        if current is None:
            raise SchedulingOperationConflict("Scheduling event no longer exists.")
        if self._immutable(current) != self._immutable(event):
            raise ValueError("Completed scheduling event changed immutable fields.")
        try:
            cursor = self._database.connection.execute(
                """
                UPDATE scheduling_events
                SET start_at = ?, start_epoch_us = ?, end_at = ?, end_epoch_us = ?,
                    timezone_name = ?, status = ?, provider_event_id = ?,
                    version = ?, updated_at = ?, active_action_operation_id = NULL,
                    reservation_start_epoch_us = NULL,
                    reservation_end_epoch_us = NULL
                WHERE event_id = ? AND version = ?
                  AND active_action_operation_id = ?
                """,
                (
                    event.start_at.isoformat(),
                    self._epoch_microseconds(event.start_at),
                    None if event.end_at is None else event.end_at.isoformat(),
                    (
                        None
                        if event.end_at is None
                        else self._epoch_microseconds(event.end_at)
                    ),
                    event.timezone_name,
                    event.status.value,
                    event.provider_event_id,
                    event.version,
                    event.updated_at.isoformat(),
                    event.event_id,
                    expected_version,
                    operation_id,
                ),
            )
            self._database.connection.commit()
        except sqlite3.IntegrityError as exc:
            self._database.connection.rollback()
            raise SchedulingOperationConflict(
                "Provider event identity conflicts with another scheduling event."
            ) from exc
        if cursor.rowcount != 1:
            raise SchedulingOperationConflict(
                "Scheduling event changed or lost its action claim."
            )
        persisted = self.get(event.event_id)
        if persisted is None:
            raise SchedulingOperationConflict("Completed scheduling event disappeared.")
        return persisted

    def attach_provider_event_id(
        self,
        event_id: str,
        provider_event_id: str,
        *,
        expected_version: int,
        operation_id: str,
        source_version: int,
    ) -> ScheduleEvent:
        """Atomically attach a provider ID and record its exact action checkpoint."""
        event_id = validate_schedule_identifier(event_id, "event_id")
        operation_id = validate_schedule_identifier(operation_id, "operation_id")
        provider_event_id = validate_provider_identifier(
            provider_event_id, "provider_event_id"
        )
        for name, value in (
            ("expected_version", expected_version),
            ("source_version", source_version),
        ):
            if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                raise ValueError(f"{name} must be a positive integer.")
        if expected_version != source_version + 1:
            raise ValueError("Provider ID attachment must follow the exact source+1 event.")
        attached_version = expected_version + 1
        now = datetime.now(timezone.utc).isoformat()
        connection = self._database.connection
        try:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                """
                UPDATE scheduling_events
                SET provider_event_id = ?, version = version + 1, updated_at = ?
                WHERE event_id = ? AND version = ?
                  AND provider_event_id IS NULL
                  AND active_action_operation_id IS NULL
                """,
                (provider_event_id, now, event_id, expected_version),
            )
            if cursor.rowcount != 1:
                connection.rollback()
                current = self.get(event_id)
                if (
                    current is not None
                    and current.version == attached_version
                    and current.provider_event_id == provider_event_id
                    and self.has_provider_id_checkpoint(
                        event_id,
                        operation_id,
                        provider_event_id,
                        source_version=source_version,
                        attached_version=attached_version,
                    )
                ):
                    return current
                raise SchedulingOperationConflict(
                    "Scheduling event changed before provider identity could be attached."
                )
            connection.execute(
                """
                INSERT INTO scheduling_provider_id_checkpoints (
                    event_id, operation_id, provider_event_id,
                    source_version, attached_version
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    operation_id,
                    provider_event_id,
                    source_version,
                    attached_version,
                ),
            )
            connection.commit()
        except sqlite3.IntegrityError as exc:
            if connection.in_transaction:
                connection.rollback()
            raise SchedulingOperationConflict(
                "Provider event identity conflicts with another scheduling event."
            ) from exc
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        persisted = self.get(event_id)
        if persisted is None:
            raise SchedulingOperationConflict(
                "Scheduling event disappeared after provider identity attachment."
            )
        return persisted

    def has_provider_id_checkpoint(
        self,
        event_id: str,
        operation_id: str,
        provider_event_id: str,
        *,
        source_version: int,
        attached_version: int,
    ) -> bool:
        """Verify the immutable operation-bound provider-ID attachment record."""
        event_id = validate_schedule_identifier(event_id, "event_id")
        operation_id = validate_schedule_identifier(operation_id, "operation_id")
        provider_event_id = validate_provider_identifier(
            provider_event_id, "provider_event_id"
        )
        if (
            not isinstance(source_version, int)
            or isinstance(source_version, bool)
            or source_version < 1
            or not isinstance(attached_version, int)
            or isinstance(attached_version, bool)
            or attached_version != source_version + 2
        ):
            return False
        row = self._database.connection.execute(
            """
            SELECT 1 FROM scheduling_provider_id_checkpoints
            WHERE event_id = ? AND operation_id = ? AND provider_event_id = ?
              AND source_version = ? AND attached_version = ?
            """,
            (
                event_id,
                operation_id,
                provider_event_id,
                source_version,
                attached_version,
            ),
        ).fetchone()
        return row is not None

    def _create_schema(self) -> None:
        connection = self._database.connection
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS scheduling_events (
                event_id TEXT PRIMARY KEY,
                candidate_id TEXT NOT NULL,
                employer_name TEXT NOT NULL,
                event_type TEXT NOT NULL CHECK(event_type IN (
                    'interview', 'trial_day', 'phone_call', 'video_call', 'other'
                )),
                location TEXT NOT NULL,
                start_at TEXT NOT NULL,
                start_epoch_us INTEGER NOT NULL,
                end_at TEXT,
                end_epoch_us INTEGER,
                timezone_name TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN (
                    'proposed', 'accepted', 'declined',
                    'reschedule_requested', 'cancelled'
                )),
                provider_event_id TEXT,
                application_id TEXT,
                version INTEGER NOT NULL CHECK(version >= 1),
                active_action_operation_id TEXT,
                reservation_start_epoch_us INTEGER,
                reservation_end_epoch_us INTEGER,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS scheduling_provider_id_checkpoints (
                event_id TEXT NOT NULL,
                operation_id TEXT NOT NULL,
                provider_event_id TEXT NOT NULL,
                source_version INTEGER NOT NULL CHECK(source_version >= 1),
                attached_version INTEGER NOT NULL
                    CHECK(attached_version = source_version + 2),
                PRIMARY KEY(event_id, operation_id),
                UNIQUE(event_id, attached_version)
            )
            """
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS scheduling_provider_id_checkpoints_no_update
            BEFORE UPDATE ON scheduling_provider_id_checkpoints
            BEGIN
                SELECT RAISE(ABORT, 'provider ID checkpoints are immutable');
            END
            """
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS scheduling_provider_id_checkpoints_no_delete
            BEFORE DELETE ON scheduling_provider_id_checkpoints
            BEGIN
                SELECT RAISE(ABORT, 'provider ID checkpoints are immutable');
            END
            """
        )
        columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(scheduling_events)").fetchall()
        }
        if "reservation_start_epoch_us" not in columns:
            connection.execute(
                "ALTER TABLE scheduling_events ADD COLUMN reservation_start_epoch_us INTEGER"
            )
        if "reservation_end_epoch_us" not in columns:
            connection.execute(
                "ALTER TABLE scheduling_events ADD COLUMN reservation_end_epoch_us INTEGER"
            )
        connection.execute(
            """CREATE UNIQUE INDEX IF NOT EXISTS idx_scheduling_provider_event
               ON scheduling_events(provider_event_id)
               WHERE provider_event_id IS NOT NULL"""
        )
        connection.execute(
            """CREATE UNIQUE INDEX IF NOT EXISTS idx_scheduling_active_action
               ON scheduling_events(active_action_operation_id)
               WHERE active_action_operation_id IS NOT NULL"""
        )
        connection.execute(
            """CREATE INDEX IF NOT EXISTS idx_scheduling_candidate_start
               ON scheduling_events(candidate_id, start_epoch_us, event_id)"""
        )
        connection.execute(
            """CREATE INDEX IF NOT EXISTS idx_scheduling_candidate_event
               ON scheduling_events(candidate_id, event_id)"""
        )
        connection.execute(
            """CREATE INDEX IF NOT EXISTS idx_scheduling_candidate_status
               ON scheduling_events(candidate_id, status)"""
        )
        connection.execute(
            """CREATE INDEX IF NOT EXISTS idx_scheduling_candidate_status_event
               ON scheduling_events(candidate_id, status, event_id)"""
        )
        connection.execute(
            """CREATE INDEX IF NOT EXISTS idx_scheduling_candidate_reservation
               ON scheduling_events(candidate_id, reservation_start_epoch_us)"""
        )
        connection.commit()

    @classmethod
    def _event_from_row(cls, row: Sequence[object]) -> ScheduleEvent:
        """Deserialize and validate one persisted scheduling-event row."""
        try:
            event = ScheduleEvent(
                event_id=row[0],
                candidate_id=row[1],
                employer_name=row[2],
                event_type=ScheduleEventType(row[3]),
                location=row[4],
                start_at=datetime.fromisoformat(row[5]),
                end_at=None if row[7] is None else datetime.fromisoformat(row[7]),
                timezone_name=row[9],
                status=ScheduleStatus(row[10]),
                provider_event_id=row[11],
                application_id=row[12],
                version=row[13],
                created_at=datetime.fromisoformat(row[14]),
                updated_at=datetime.fromisoformat(row[15]),
            )
            if row[6] != cls._epoch_microseconds(event.start_at):
                raise ValueError("Persisted start timestamp index is inconsistent.")
            expected_end = (
                None
                if event.end_at is None
                else cls._epoch_microseconds(event.end_at)
            )
            if row[8] != expected_end:
                raise ValueError("Persisted end timestamp index is inconsistent.")
            return event
        except (IndexError, TypeError, ValueError) as exc:
            raise ValueError("Persisted scheduling event is malformed.") from exc

    @staticmethod
    def _insert_values(event: ScheduleEvent) -> tuple[object, ...]:
        return (
            event.event_id,
            event.candidate_id,
            event.employer_name,
            event.event_type.value,
            event.location,
            event.start_at.isoformat(),
            SQLiteSchedulingRepository._epoch_microseconds(event.start_at),
            None if event.end_at is None else event.end_at.isoformat(),
            (
                None
                if event.end_at is None
                else SQLiteSchedulingRepository._epoch_microseconds(event.end_at)
            ),
            event.timezone_name,
            event.status.value,
            event.provider_event_id,
            event.application_id,
            event.version,
            event.created_at.isoformat(),
            event.updated_at.isoformat(),
        )

    @staticmethod
    def _immutable(event: ScheduleEvent) -> tuple[object, ...]:
        return (
            event.event_id,
            event.candidate_id,
            event.employer_name,
            event.event_type,
            event.location,
            event.application_id,
            event.created_at,
        )

    @staticmethod
    def _overlaps(
        first_start: datetime,
        first_end: datetime | None,
        second_start: datetime,
        second_end: datetime | None,
    ) -> bool:
        first_stop = first_start if first_end is None else first_end
        second_stop = second_start if second_end is None else second_end
        if first_stop == first_start and second_stop == second_start:
            return first_start == second_start
        if first_stop == first_start:
            return second_start <= first_start < second_stop
        if second_stop == second_start:
            return first_start <= second_start < first_stop
        return first_start < second_stop and second_start < first_stop

    @staticmethod
    def _overlaps_epoch(
        first_start: int,
        first_end: int | None,
        second_start: int,
        second_end: int | None,
    ) -> bool:
        first_stop = first_start if first_end is None else first_end
        second_stop = second_start if second_end is None else second_end
        if first_stop == first_start and second_stop == second_start:
            return first_start == second_start
        if first_stop == first_start:
            return second_start <= first_start < second_stop
        if second_stop == second_start:
            return first_start <= second_start < first_stop
        return first_start < second_stop and second_start < first_stop

    @staticmethod
    def _epoch_microseconds(value: datetime) -> int:
        utc_value = normalize_aware_datetime(value, "timestamp")
        epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
        delta = utc_value - epoch
        return (
            delta.days * 86_400_000_000
            + delta.seconds * 1_000_000
            + delta.microseconds
        )
