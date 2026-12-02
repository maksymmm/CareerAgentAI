"""Owner-scoped read-only scheduling projections without schema initialization."""

import json
from dataclasses import asdict
from datetime import datetime
from typing import Any

from career_agent_ai.application.scheduling.models import (
    HumanScheduleView,
    ScheduleStatus,
    normalize_aware_datetime,
    validate_canonical_utc_datetime,
    validate_schedule_identifier,
    validate_timezone_name,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_external_action_repository import (
    SQLiteExternalActionOperationRepository,
)
from career_agent_ai.application.storage.sqlite_scheduling_repository import SQLiteSchedulingRepository

_VISIBLE_COLUMNS = (
    "event_id, candidate_id, employer_name, event_type, location, "
    "start_at, start_epoch_us, end_at, end_epoch_us, timezone_name, "
    "status, NULL, NULL, version, created_at, updated_at "
)


class SQLiteCandidateSchedule:
    """Read existing candidate events without provider identities or action claims."""

    def __init__(self, database_path: str) -> None:
        self._database_path = database_path

    def get_snapshot(self, event_id: str, *, user_id: str) -> dict[str, Any]:
        """Return exact local-time details only after SQL ownership filtering."""
        owner = validate_schedule_identifier(user_id, "user_id")
        identifier = validate_schedule_identifier(event_id, "event_id")
        database = SQLiteDatabase.open_read_only(self._database_path)
        try:
            # Match the domain deserializer's scalar layout, substituting NULL for
            # private provider/application identifiers rather than loading them.
            row = database.connection.execute(
                "SELECT " + _VISIBLE_COLUMNS +
                "FROM scheduling_events WHERE candidate_id = ? AND event_id = ?",
                (owner, identifier),
            ).fetchone()
            if row is None:
                raise KeyError("Schedule event not found.")
            return {"schema_version": 1, "event": self._snapshot(row)}
        finally:
            database.close()

    def get_pending_action(self, event_id: str, *, user_id: str) -> dict[str, Any]:
        """Discover one durable candidate-owned calendar action without provider I/O."""
        owner = validate_schedule_identifier(user_id, "user_id")
        identifier = validate_schedule_identifier(event_id, "event_id")
        database = SQLiteDatabase.open_read_only(self._database_path)
        connection = database.connection
        try:
            # Both SELECTs must observe one SQLite snapshot. Without an explicit
            # read transaction a concurrent terminal write can commit between the
            # event and operation lookups, producing a false outcome="none".
            connection.execute("BEGIN")
            row = connection.execute(
                "SELECT " + _VISIBLE_COLUMNS + ", active_action_operation_id "
                "FROM scheduling_events WHERE candidate_id = ? AND event_id = ?",
                (owner, identifier),
            ).fetchone()
            if row is None:
                raise KeyError("Schedule event not found.")

            try:
                event = SQLiteSchedulingRepository._event_from_row(row[:16])
                active_pointer = row[16]
                if active_pointer is not None:
                    active_pointer = validate_schedule_identifier(
                        active_pointer, "active_action_operation_id"
                    )
                operations = connection.execute(
                    """
                    SELECT operation_id, action_type, payload_json, status,
                           result_json, created_at, updated_at, resource_id,
                           identity_fingerprint
                    FROM external_action_operations
                    WHERE resource_id = ?
                      AND action_type IN (
                        'calendar.accept', 'calendar.decline', 'calendar.reschedule'
                      )
                      AND status IN ('prepared', 'in_progress', 'reconciliation_required')
                    ORDER BY operation_id
                    LIMIT 2
                    """,
                    (identifier,),
                ).fetchall()
                if len(operations) > 1:
                    raise ValueError("Multiple pending actions reference one schedule event.")
                if not operations:
                    if active_pointer is not None:
                        raise ValueError("Active schedule action pointer has no pending operation.")
                    result = {"schema_version": 1, "outcome": "none"}
                    connection.commit()
                    return result

                (
                    operation_id,
                    action_type,
                    payload_json,
                    operation_status,
                    result_json,
                    created_at,
                    updated_at,
                    resource_id,
                    identity_fingerprint,
                ) = operations[0]
                operation_id = validate_schedule_identifier(operation_id, "operation_id")
                if resource_id != identifier or (
                    active_pointer is not None and active_pointer != operation_id
                ):
                    raise ValueError("Pending schedule action identity conflicts with its event.")
                if operation_status not in {
                    "prepared", "in_progress", "reconciliation_required"
                } or result_json is not None:
                    raise ValueError("Pending schedule action lifecycle is malformed.")

                payload = self._load_unique_object(payload_json)
                expected_fingerprint = SQLiteExternalActionOperationRepository._identity_fingerprint(
                    operation_id, action_type, payload
                )
                if (
                    expected_fingerprint is None
                    or identity_fingerprint != expected_fingerprint
                ):
                    raise ValueError("Pending schedule action fingerprint is inconsistent.")
                base_keys = {
                    "event_id", "event_version", "event_start_at", "event_end_at",
                    "event_timezone_name", "event_status",
                }
                if action_type == "calendar.reschedule":
                    expected_keys = base_keys | {"start_at", "end_at", "timezone_name"}
                elif action_type in {"calendar.accept", "calendar.decline"}:
                    expected_keys = base_keys
                else:
                    raise ValueError("Pending schedule action type is unsupported.")
                if set(payload) != expected_keys or payload.get("event_id") != identifier:
                    raise ValueError("Pending schedule action payload identity is malformed.")

                source_version = payload["event_version"]
                if (
                    not isinstance(source_version, int)
                    or isinstance(source_version, bool)
                    or source_version < 1
                ):
                    raise ValueError("Pending schedule action source version is malformed.")
                source_start = self._parse_timestamp(
                    payload["event_start_at"], "event_start_at"
                )
                source_end = self._parse_optional_timestamp(
                    payload["event_end_at"], "event_end_at"
                )
                source_timezone = validate_timezone_name(
                    payload["event_timezone_name"]
                )
                source_status = ScheduleStatus(payload["event_status"])
                allowed_sources = (
                    {ScheduleStatus.PROPOSED, ScheduleStatus.ACCEPTED,
                     ScheduleStatus.RESCHEDULE_REQUESTED}
                    if action_type == "calendar.reschedule"
                    else {ScheduleStatus.PROPOSED, ScheduleStatus.RESCHEDULE_REQUESTED}
                )
                if source_status not in allowed_sources:
                    raise ValueError("Pending schedule action source status is invalid.")

                source_matches = (
                    event.version == source_version
                    and event.status == source_status
                    and event.start_at == source_start
                    and event.end_at == source_end
                    and event.timezone_name == source_timezone
                )
                target = None
                if action_type == "calendar.reschedule":
                    target_start = self._parse_timestamp(payload["start_at"], "start_at")
                    target_end = self._parse_optional_timestamp(payload["end_at"], "end_at")
                    target_timezone = validate_timezone_name(payload["timezone_name"])
                    if target_end is not None and target_end <= target_start:
                        raise ValueError("Pending reschedule target interval is invalid.")
                    target = {
                        "start_at": target_start.isoformat(),
                        "end_at": None if target_end is None else target_end.isoformat(),
                        "timezone_name": target_timezone,
                    }
                    target_matches = (
                        event.version == source_version + 1
                        and event.status == ScheduleStatus.RESCHEDULE_REQUESTED
                        and event.start_at == target_start
                        and event.end_at == target_end
                        and event.timezone_name == target_timezone
                    )
                else:
                    target_status = (
                        ScheduleStatus.ACCEPTED
                        if action_type == "calendar.accept"
                        else ScheduleStatus.DECLINED
                    )
                    target_matches = (
                        event.version == source_version + 1
                        and event.status == target_status
                        and event.start_at == source_start
                        and event.end_at == source_end
                        and event.timezone_name == source_timezone
                    )

                created = self._parse_timestamp(created_at, "created_at")
                updated = self._parse_timestamp(updated_at, "updated_at")
                if updated < created:
                    raise ValueError("Pending schedule action timestamps are malformed.")
                if active_pointer is not None:
                    # A verified no-effect reconciliation returns the same operation
                    # to PREPARED while retaining its event claim for a same-intent retry.
                    if not source_matches:
                        raise ValueError("Active schedule action does not match the source event.")
                    relation = "source"
                elif operation_status == "prepared":
                    if not source_matches:
                        raise ValueError("Prepared schedule action is stale.")
                    relation = "source"
                elif source_matches:
                    relation = "source"
                elif target_matches:
                    relation = "applied"
                else:
                    raise ValueError("Pending schedule action does not match the event version.")

                result = {
                    "schema_version": 1,
                    "outcome": "pending",
                    "event_id": identifier,
                    "action": action_type.removeprefix("calendar."),
                    "operation_status": operation_status,
                    "source_state_version": source_version,
                    "current_state_version": event.version,
                    "event_status": event.status.value,
                    "state_relation": relation,
                    "target": target,
                }
            except (KeyError, TypeError, ValueError, OverflowError) as exc:
                raise ValueError("Persisted candidate schedule action is malformed.") from exc
            connection.commit()
            return result
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            database.close()

    @staticmethod
    def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Persisted candidate schedule action contains duplicate JSON keys.")
            result[key] = value
        return result

    @classmethod
    def _load_unique_object(cls, value: str) -> dict[str, Any]:
        try:
            loaded = json.loads(
                value,
                object_pairs_hook=cls._unique_json_object,
                parse_constant=lambda token: (_ for _ in ()).throw(
                    ValueError(f"Invalid JSON constant: {token}.")
                ),
            )
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError("Persisted candidate schedule action JSON is malformed.") from exc
        if not isinstance(loaded, dict):
            raise ValueError("Persisted candidate schedule action must be a JSON object.")
        return loaded

    @staticmethod
    def _parse_timestamp(value: Any, field: str) -> datetime:
        if not isinstance(value, str):
            raise ValueError(f"{field} must be a timestamp.")
        try:
            parsed = datetime.fromisoformat(value)
            validate_canonical_utc_datetime(parsed, field)
            return normalize_aware_datetime(parsed, field)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{field} is malformed.") from exc

    @classmethod
    def _parse_optional_timestamp(cls, value: Any, field: str) -> datetime | None:
        if value is None:
            return None
        return cls._parse_timestamp(value, field)

    def list_page(self, *, user_id: str, limit: int = 25,
                  after: str | None = None,
                  status: ScheduleStatus | None = None) -> dict[str, Any]:
        """Read bounded ID-ordered owned events without private fields or calendar I/O."""
        owner = validate_schedule_identifier(user_id, "user_id")
        cursor = "" if after is None else validate_schedule_identifier(after, "after")
        if after is not None and cursor != after:
            raise ValueError("after must be a canonical event identity.")
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("limit must be an integer between 1 and 100.")
        if status is not None and not isinstance(status, ScheduleStatus):
            raise TypeError("status must be a ScheduleStatus.")
        database = SQLiteDatabase.open_read_only(self._database_path)
        try:
            # Bound in SQL, using the owner/ID index installed only by writable startup.
            where = "candidate_id = ? AND event_id > ?"
            parameters: tuple[Any, ...] = (owner, cursor)
            if status is not None:
                where += " AND status = ?"
                parameters += (status.value,)
            rows = database.connection.execute(
                "SELECT " + _VISIBLE_COLUMNS + "FROM scheduling_events WHERE " +
                where + " ORDER BY event_id LIMIT ?", parameters + (limit + 1,),
            ).fetchall()
            items = [self._snapshot(row) for row in rows[:limit]]
            return {"schema_version": 1, "items": items,
                    "next_after": items[-1]["event_id"] if len(rows) > limit else None}
        finally:
            database.close()

    @staticmethod
    def _snapshot(row: tuple[Any, ...]) -> dict[str, Any]:
        event = SQLiteSchedulingRepository._event_from_row(row)
        view = asdict(HumanScheduleView.from_event(event))
        view["event_type"] = event.event_type.value
        view["status"] = event.status.value
        view["state_version"] = event.version
        view["start_at"] = event.start_at.isoformat()
        view["end_at"] = None if event.end_at is None else event.end_at.isoformat()
        return view
