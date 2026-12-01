"""Read-only owner-scoped discovery of active candidate calendar actions."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from career_agent_ai.application.external_actions.external_action_operation import (
    ExternalActionStatus,
)
from career_agent_ai.application.scheduling.calendar_action_fingerprint import (
    calendar_action_fingerprint,
)
from career_agent_ai.application.scheduling.models import (
    ScheduleStatus,
    normalize_aware_datetime,
    validate_schedule_identifier,
    validate_timezone_name,
)
from career_agent_ai.application.storage.sqlite_candidate_schedule import (
    SQLiteCandidateSchedule,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase

_SOURCE_FIELDS = {
    "event_id",
    "event_version",
    "event_start_at",
    "event_end_at",
    "event_timezone_name",
    "event_status",
}
_TARGET_FIELDS = {"start_at", "end_at", "timezone_name"}
_ALLOWED_STATUSES = {
    ExternalActionStatus.IN_PROGRESS.value,
    ExternalActionStatus.RECONCILIATION_REQUIRED.value,
}
_ALLOWED_ACTIONS = {
    "calendar.accept": {ScheduleStatus.PROPOSED.value, ScheduleStatus.RESCHEDULE_REQUESTED.value},
    "calendar.decline": {ScheduleStatus.PROPOSED.value, ScheduleStatus.RESCHEDULE_REQUESTED.value},
    "calendar.reschedule": {
        ScheduleStatus.PROPOSED.value,
        ScheduleStatus.ACCEPTED.value,
        ScheduleStatus.RESCHEDULE_REQUESTED.value,
    },
}
_MAX_PAYLOAD_BYTES = 16_384
_MAX_JSON_DEPTH = 32
_MAX_SQLITE_INTEGER = (1 << 63) - 1


class SQLiteCandidateScheduleActions:
    """Discover pending owner-owned calendar actions without exposing provider state."""

    def __init__(self, database_path: str) -> None:
        self._database_path = database_path

    def list_page(
        self,
        *,
        user_id: str,
        limit: int = 25,
        after: str | None = None,
    ) -> dict[str, Any]:
        """Return a bounded keyset page from one read-only SQLite snapshot."""
        owner = validate_schedule_identifier(user_id, "user_id")
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("limit must be an integer between 1 and 100.")
        cursor = "" if after is None else validate_schedule_identifier(after, "after")
        if after is not None and cursor != after:
            raise ValueError("after must be a canonical event identity.")

        database = SQLiteDatabase.open_read_only(self._database_path)
        try:
            connection = database.connection
            connection.execute("BEGIN")
            rows = connection.execute(
                """
                SELECT *
                FROM (
                    SELECT event_id, candidate_id, employer_name, event_type, location,
                           start_at, start_epoch_us, end_at, end_epoch_us, timezone_name,
                           status, NULL, NULL, version, created_at, updated_at,
                           active_action_operation_id AS operation_id,
                           0 AS pointerless,
                           1 AS operation_match_count
                    FROM scheduling_events
                    WHERE candidate_id = ?
                      AND event_id > ?
                      AND active_action_operation_id IS NOT NULL
                    UNION ALL
                    SELECT e.event_id, e.candidate_id, e.employer_name, e.event_type,
                           e.location, e.start_at, e.start_epoch_us, e.end_at,
                           e.end_epoch_us, e.timezone_name, e.status, NULL, NULL,
                           e.version, e.created_at, e.updated_at,
                           (
                               SELECT operation_id
                               FROM external_action_operations
                               WHERE action_type = 'calendar.accept'
                                 AND status = 'reconciliation_required'
                                 AND json_valid(payload_json)
                                 AND json_extract(payload_json, '$.event_id') = e.event_id
                                 AND json_extract(payload_json, '$.event_version') = e.version - 1
                               LIMIT 1
                           ) AS operation_id,
                           1 AS pointerless,
                           (
                               SELECT COUNT(*)
                               FROM (
                                   SELECT 1
                                   FROM external_action_operations
                                   WHERE action_type = 'calendar.accept'
                                     AND status = 'reconciliation_required'
                                     AND json_valid(payload_json)
                                     AND json_extract(payload_json, '$.event_id') = e.event_id
                                     AND json_extract(payload_json, '$.event_version') = e.version - 1
                                   LIMIT 2
                               )
                           ) AS operation_match_count
                    FROM scheduling_events AS e INDEXED BY idx_scheduling_candidate_pointerless_accept
                    WHERE e.candidate_id = ?
                      AND e.event_id > ?
                      AND e.active_action_operation_id IS NULL
                      AND e.status = 'accepted'
                      AND e.version > 1
                      AND EXISTS (
                          SELECT 1
                          FROM external_action_operations
                          WHERE action_type = 'calendar.accept'
                            AND status = 'reconciliation_required'
                            AND json_valid(payload_json)
                            AND json_extract(payload_json, '$.event_id') = e.event_id
                            AND json_extract(payload_json, '$.event_version') = e.version - 1
                          LIMIT 1
                      )
                    UNION ALL
                    SELECT e.event_id, e.candidate_id, e.employer_name, e.event_type,
                           e.location, e.start_at, e.start_epoch_us, e.end_at,
                           e.end_epoch_us, e.timezone_name, e.status, NULL, NULL,
                           e.version, e.created_at, e.updated_at,
                           (
                               SELECT operation_id
                               FROM external_action_operations
                               WHERE action_type = 'calendar.reschedule'
                                 AND status = 'reconciliation_required'
                                 AND json_valid(payload_json)
                                 AND json_extract(payload_json, '$.event_id') = e.event_id
                                 AND json_extract(payload_json, '$.event_version') = e.version - 1
                               LIMIT 1
                           ) AS operation_id,
                           2 AS pointerless,
                           (
                               SELECT COUNT(*)
                               FROM (
                                   SELECT 1
                                   FROM external_action_operations
                                   WHERE action_type = 'calendar.reschedule'
                                     AND status = 'reconciliation_required'
                                     AND json_valid(payload_json)
                                     AND json_extract(payload_json, '$.event_id') = e.event_id
                                     AND json_extract(payload_json, '$.event_version') = e.version - 1
                                   LIMIT 2
                               )
                           ) AS operation_match_count
                    FROM scheduling_events AS e INDEXED BY idx_scheduling_candidate_pointerless_reschedule
                    WHERE e.candidate_id = ?
                      AND e.event_id > ?
                      AND e.active_action_operation_id IS NULL
                      AND e.status = 'reschedule_requested'
                      AND e.version > 1
                      AND EXISTS (
                          SELECT 1
                          FROM external_action_operations
                          WHERE action_type = 'calendar.reschedule'
                            AND status = 'reconciliation_required'
                            AND json_valid(payload_json)
                            AND json_extract(payload_json, '$.event_id') = e.event_id
                            AND json_extract(payload_json, '$.event_version') = e.version - 1
                          LIMIT 1
                      )
                )
                ORDER BY event_id
                LIMIT ?
                """,
                (owner, cursor, owner, cursor, owner, cursor, limit + 1),
            ).fetchall()
            items = []
            for row in rows[:limit]:
                pointerless = row[17] in {1, 2}
                if pointerless and row[18] != 1:
                    raise ValueError(
                        "Pointerless candidate calendar action is not uniquely bound."
                    )
                items.append(
                    self._action_from_row(
                        row, connection=connection, pointerless=pointerless
                    )
                )
            return {
                "schema_version": 1,
                "items": items,
                "next_after": (
                    items[-1]["event"]["event_id"] if len(rows) > limit else None
                ),
            }
        finally:
            if database.connection.in_transaction:
                database.connection.rollback()
            database.close()

    @classmethod
    def _action_from_row(
        cls,
        row: tuple[Any, ...],
        *,
        connection: Any,
        pointerless: bool = False,
    ) -> dict[str, Any]:
        """Validate one active or exact pointerless acceptance before projection."""
        try:
            event = SQLiteCandidateSchedule._snapshot(row[:16])
            operation_id = cls._identifier(row[16], "operation_id")
            operation_row = connection.execute(
                """
                SELECT action_type, status, payload_json
                FROM external_action_operations
                WHERE operation_id = ?
                """,
                (operation_id,),
            ).fetchone()
            if operation_row is None:
                raise ValueError("active action operation is missing")
            action_type, operation_status, encoded_payload = operation_row
            if action_type not in _ALLOWED_ACTIONS or operation_status not in _ALLOWED_STATUSES:
                raise ValueError("active action lifecycle is not recoverable")
            payload = cls._json_object(encoded_payload)
            if pointerless:
                if (
                    action_type not in {"calendar.accept", "calendar.reschedule"}
                    or operation_status != ExternalActionStatus.RECONCILIATION_REQUIRED.value
                ):
                    raise ValueError("pointerless calendar action lifecycle is not recoverable")
                expected_fields = _SOURCE_FIELDS | (
                    _TARGET_FIELDS if action_type == "calendar.reschedule" else set()
                )
                if set(payload) != expected_fields:
                    raise ValueError("pointerless calendar action payload has unexpected fields")
                source_version = payload["event_version"]
                source_status = payload["event_status"]
                source_start = payload["event_start_at"]
                source_end = payload["event_end_at"]
                source_timezone = payload["event_timezone_name"]
                if (
                    type(source_version) is not int
                    or not 1 <= source_version < _MAX_SQLITE_INTEGER
                    or source_version + 1 != event["state_version"]
                    or source_status not in _ALLOWED_ACTIONS[action_type]
                    or payload["event_id"] != event["event_id"]
                    or not isinstance(source_start, str)
                    or not isinstance(source_timezone, str)
                    or (source_end is not None and not isinstance(source_end, str))
                ):
                    raise ValueError("pointerless calendar action source snapshot is malformed")
                normalized_source_start = normalize_aware_datetime(
                    datetime.fromisoformat(source_start), "event_start_at"
                )
                normalized_source_end = (
                    None
                    if source_end is None
                    else normalize_aware_datetime(
                        datetime.fromisoformat(source_end), "event_end_at"
                    )
                )
                normalized_source_timezone = validate_timezone_name(source_timezone)
                if (
                    normalized_source_start.isoformat() != source_start
                    or (
                        None
                        if normalized_source_end is None
                        else normalized_source_end.isoformat()
                    ) != source_end
                    or normalized_source_timezone != source_timezone
                ):
                    raise ValueError("pointerless calendar action source snapshot is not canonical")
                if action_type == "calendar.accept":
                    target_status = ScheduleStatus.ACCEPTED
                    target = {
                        "start_at": source_start,
                        "end_at": source_end,
                        "timezone_name": source_timezone,
                    }
                else:
                    target_status = ScheduleStatus.RESCHEDULE_REQUESTED
                    target = cls._reschedule_target(payload)
                if (
                    event["status"] != target_status.value
                    or event["start_at"] != target["start_at"]
                    or event["end_at"] != target["end_at"]
                    or event["timezone_name"] != target["timezone_name"]
                ):
                    raise ValueError("pointerless calendar action does not match the exact target event")
                source_event = dict(event)
                source_event["state_version"] = source_version
                source_event["status"] = source_status
                source_event["start_at"] = source_start
                source_event["end_at"] = source_end
                source_event["timezone_name"] = source_timezone
                return {
                    "action_kind": action_type.removeprefix("calendar."),
                    "operation_status": operation_status,
                    "source_state_version": source_version,
                    "action_fingerprint": calendar_action_fingerprint(
                        operation_id, action_type, payload
                    ),
                    "event": source_event,
                    "target": target,
                }

            expected_fields = _SOURCE_FIELDS | (
                _TARGET_FIELDS if action_type == "calendar.reschedule" else set()
            )
            if set(payload) != expected_fields:
                raise ValueError("operation payload has unexpected fields")
            if (
                payload["event_id"] != event["event_id"]
                or type(payload["event_version"]) is not int
                or not 1 <= payload["event_version"] <= _MAX_SQLITE_INTEGER
                or payload["event_version"] != event["state_version"]
                or payload["event_start_at"] != event["start_at"]
                or payload["event_end_at"] != event["end_at"]
                or payload["event_timezone_name"] != event["timezone_name"]
                or payload["event_status"] != event["status"]
                or event["status"] not in _ALLOWED_ACTIONS[action_type]
            ):
                raise ValueError("operation source snapshot does not match the owned event")

            if action_type == "calendar.reschedule":
                target = cls._reschedule_target(payload)
            else:
                target = {
                    "start_at": event["start_at"],
                    "end_at": event["end_at"],
                    "timezone_name": event["timezone_name"],
                }
            return {
                "action_kind": action_type.removeprefix("calendar."),
                "operation_status": operation_status,
                "source_state_version": event["state_version"],
                "action_fingerprint": calendar_action_fingerprint(
                    operation_id, action_type, payload
                ),
                "event": event,
                "target": target,
            }
        except (KeyError, TypeError, ValueError, UnicodeError, RecursionError) as exc:
            raise ValueError("Persisted candidate schedule action is malformed.") from exc

    @staticmethod
    def _identifier(value: Any, field: str) -> str:
        if not isinstance(value, str):
            raise ValueError(f"{field} is malformed.")
        normalized = validate_schedule_identifier(value, field)
        if normalized != value:
            raise ValueError(f"{field} is not canonical.")
        return normalized

    @staticmethod
    def _reschedule_target(payload: dict[str, Any]) -> dict[str, Any]:
        raw_start = payload["start_at"]
        raw_end = payload["end_at"]
        raw_timezone = payload["timezone_name"]
        if not isinstance(raw_start, str) or not isinstance(raw_timezone, str):
            raise ValueError("reschedule target is malformed")
        if raw_end is not None and not isinstance(raw_end, str):
            raise ValueError("reschedule end is malformed")
        start = normalize_aware_datetime(datetime.fromisoformat(raw_start), "start_at")
        end = (
            None
            if raw_end is None
            else normalize_aware_datetime(datetime.fromisoformat(raw_end), "end_at")
        )
        timezone_name = validate_timezone_name(raw_timezone)
        if timezone_name != raw_timezone or (end is not None and end <= start):
            raise ValueError("reschedule target is not canonical")
        return {
            "start_at": start.isoformat(),
            "end_at": None if end is None else end.isoformat(),
            "timezone_name": timezone_name,
        }

    @staticmethod
    def _json_object(encoded: Any) -> dict[str, Any]:
        if not isinstance(encoded, str):
            raise ValueError("operation payload must be text")
        try:
            encoded_size = len(encoded.encode("utf-8", errors="strict"))
        except UnicodeError as exc:
            raise ValueError("operation payload is not valid UTF-8") from exc
        if encoded_size > _MAX_PAYLOAD_BYTES:
            raise ValueError("operation payload exceeds its size bound")

        depth = 0
        in_string = False
        escaped = False
        for character in encoded:
            if in_string:
                if escaped:
                    escaped = False
                elif character == "\\":
                    escaped = True
                elif character == '"':
                    in_string = False
                continue
            if character == '"':
                in_string = True
            elif character in "[{":
                depth += 1
                if depth > _MAX_JSON_DEPTH:
                    raise ValueError("operation payload nesting exceeds its bound")
            elif character in "]}":
                depth -= 1
                if depth < 0:
                    raise ValueError("operation payload structure is malformed")

        if in_string or depth != 0:
            raise ValueError("operation payload structure is malformed")

        def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            result: dict[str, Any] = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("duplicate operation payload member")
                result[key] = value
            return result

        value = json.loads(
            encoded,
            object_pairs_hook=unique_object,
            parse_constant=lambda token: (_ for _ in ()).throw(
                ValueError(f"invalid JSON constant: {token}")
            ),
        )
        if not isinstance(value, dict):
            raise ValueError("operation payload must be an object")
        return value
