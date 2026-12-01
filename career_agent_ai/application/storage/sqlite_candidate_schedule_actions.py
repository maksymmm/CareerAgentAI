"""Read-only owner-scoped discovery of active candidate calendar actions."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from career_agent_ai.application.external_actions.external_action_operation import (
    ExternalActionStatus,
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
from career_agent_ai.application.scheduling.scheduling_repository import (
    ScheduleActionCursorStaleError,
)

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
        revision: str | None = None,
    ) -> dict[str, Any]:
        """Return one bounded page fenced to the owner collection revision."""
        owner = validate_schedule_identifier(user_id, "user_id")
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("limit must be an integer between 1 and 100.")
        cursor = "" if after is None else validate_schedule_identifier(after, "after")
        if after is not None and cursor != after:
            raise ValueError("after must be a canonical event identity.")
        if after is None:
            if revision is not None:
                raise ValueError("revision is valid only with an after cursor.")
            expected_revision = None
        else:
            if revision is None:
                raise ValueError("revision is required with an after cursor.")
            expected_revision = self._revision_value(revision)

        database = SQLiteDatabase.open_read_only(self._database_path)
        try:
            connection = database.connection
            connection.execute("BEGIN")
            revision_row = connection.execute(
                "SELECT revision FROM candidate_schedule_action_revisions WHERE candidate_id = ?",
                (owner,),
            ).fetchone()
            current_revision = 0 if revision_row is None else revision_row[0]
            if (
                type(current_revision) is not int
                or not 0 <= current_revision <= _MAX_SQLITE_INTEGER
            ):
                raise ValueError("Persisted candidate schedule-action revision is malformed.")
            if expected_revision is not None and expected_revision != current_revision:
                raise ScheduleActionCursorStaleError(
                    "Candidate schedule actions changed; reload the first page."
                )
            rows = connection.execute(
                """
                SELECT event_id, candidate_id, employer_name, event_type, location,
                       start_at, start_epoch_us, end_at, end_epoch_us, timezone_name,
                       status, NULL, NULL, version, created_at, updated_at,
                       active_action_operation_id
                FROM scheduling_events
                WHERE candidate_id = ?
                  AND event_id > ?
                  AND active_action_operation_id IS NOT NULL
                ORDER BY event_id
                LIMIT ?
                """,
                (owner, cursor, limit + 1),
            ).fetchall()
            items = [
                self._action_from_row(row, connection=connection)
                for row in rows[:limit]
            ]
            return {
                "schema_version": 1,
                "revision": str(current_revision),
                "items": items,
                "next_after": (
                    items[-1]["event"]["event_id"] if len(rows) > limit else None
                ),
            }
        finally:
            if database.connection.in_transaction:
                database.connection.rollback()
            database.close()

    @staticmethod
    def _revision_value(value: Any) -> int:
        """Parse one canonical signed-64-bit collection revision."""
        if (
            not isinstance(value, str)
            or not value.isascii()
            or not value.isdecimal()
            or len(value) > 19
            or (len(value) > 1 and value.startswith("0"))
        ):
            raise ValueError("revision must be a canonical decimal string.")
        parsed = int(value)
        if parsed > _MAX_SQLITE_INTEGER:
            raise ValueError("revision exceeds SQLite integer range.")
        return parsed

    @classmethod
    def _action_from_row(cls, row: tuple[Any, ...], *, connection: Any) -> dict[str, Any]:
        """Validate one event/operation binding before returning its safe projection."""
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
