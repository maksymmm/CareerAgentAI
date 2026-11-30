"""Durable no-network calendar provider with authoritative reconciliation evidence."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from enum import Enum
from hashlib import sha256
from typing import Callable

from career_agent_ai.application.scheduling.calendar_adapter import (
    CalendarEvidence,
    CalendarEvidenceState,
    PreCalendarActionError,
)
from career_agent_ai.application.scheduling.fake_calendar_adapter import FakeCalendarAdapter
from career_agent_ai.application.scheduling.models import (
    ScheduleEvent,
    ScheduleEventType,
    ScheduleStatus,
    validate_schedule_identifier,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase


class SandboxCalendarOutcome(str, Enum):
    SUCCESS = "success"
    NO_EFFECT = "no_effect"
    INTERRUPTED_BEFORE_EFFECT = "interrupted_before_effect"
    TIMEOUT_AFTER_EFFECT = "timeout_after_effect"


SandboxCalendarOutcomePlan = Callable[[str, int], SandboxCalendarOutcome]

_CALENDAR_EVENT_SNAPSHOT_FIELDS = frozenset({
    "event_id",
    "candidate_id",
    "employer_name",
    "event_type",
    "location",
    "start_at",
    "timezone_name",
    "status",
    "end_at",
    "provider_event_id",
    "application_id",
    "version",
    "created_at",
    "updated_at",
})
_CALENDAR_EVENT_TEXT_FIELDS = (
    "event_id",
    "candidate_id",
    "employer_name",
    "event_type",
    "location",
    "start_at",
    "timezone_name",
    "status",
    "created_at",
    "updated_at",
)
_CALENDAR_EVENT_NULLABLE_TEXT_FIELDS = (
    "end_at",
    "provider_event_id",
    "application_id",
)
_MAX_CALENDAR_EVENT_SNAPSHOT_BYTES = 32 * 1024
_MAX_SQLITE_INTEGER = (1 << 63) - 1
_NO_EFFECT_ATTEMPT_OUTCOMES = frozenset({
    SandboxCalendarOutcome.NO_EFFECT.value,
    SandboxCalendarOutcome.INTERRUPTED_BEFORE_EFFECT.value,
})
_EFFECT_ATTEMPT_OUTCOMES = frozenset({
    SandboxCalendarOutcome.SUCCESS.value,
    SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT.value,
})


def _attempt_history_matches(
    attempts: list[tuple[object, object]], *, effect_present: bool
) -> bool:
    """Require a complete, sequential attempt ledger consistent with the effect row."""
    if not attempts:
        return False
    effect_outcome_seen = False
    for expected_attempt, (attempt_no, outcome) in enumerate(attempts, start=1):
        if type(attempt_no) is not int or attempt_no != expected_attempt:
            return False
        if outcome in _NO_EFFECT_ATTEMPT_OUTCOMES:
            if effect_outcome_seen:
                return False
        elif outcome in _EFFECT_ATTEMPT_OUTCOMES:
            if effect_outcome_seen or expected_attempt != len(attempts):
                return False
            effect_outcome_seen = True
        else:
            return False
    return effect_outcome_seen if effect_present else not effect_outcome_seen


def _unique_json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Reject duplicate JSON members instead of silently accepting the last value."""
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Sandbox calendar evidence contains a duplicate JSON member.")
        result[key] = value
    return result


def _reject_non_finite_json_constant(value: str) -> object:
    raise ValueError("Sandbox calendar evidence contains a non-finite JSON constant.")


def _require_flat_json_object(encoded: str) -> None:
    """Bound parsing to the flat object shape emitted by _encode_event."""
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
        elif character in "{[":
            depth += 1
            if depth > 1:
                raise ValueError("Sandbox calendar evidence contains nested JSON.")
        elif character in "}]":
            depth -= 1
            if depth < 0:
                raise ValueError("Sandbox calendar evidence has invalid JSON structure.")
    if in_string or depth != 0:
        raise ValueError("Sandbox calendar evidence has invalid JSON structure.")


def _is_sha256_hex(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )


class SQLiteSandboxCalendarProvider(FakeCalendarAdapter):
    """SQLite-backed sandbox calendar with durable idempotency and evidence."""

    def __init__(
        self,
        database: SQLiteDatabase,
        plan: SandboxCalendarOutcomePlan | None = None,
    ) -> None:
        super().__init__()
        self._database = database
        self._plan = plan or (lambda _key, _attempt: SandboxCalendarOutcome.SUCCESS)
        connection = database.connection
        connection.execute(
            """CREATE TABLE IF NOT EXISTS sandbox_calendar_intents (
                operation_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL
            )"""
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS sandbox_calendar_attempts (
                operation_id TEXT NOT NULL, attempt_no INTEGER NOT NULL,
                outcome TEXT NOT NULL, PRIMARY KEY(operation_id, attempt_no)
            )"""
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS sandbox_calendar_effects (
                operation_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL,
                action TEXT NOT NULL, event_json TEXT NOT NULL,
                replays INTEGER NOT NULL DEFAULT 0
            )"""
        )
        connection.commit()

    def _deliver(
        self,
        action: str,
        operation_id: str,
        delivered: ScheduleEvent,
        *,
        source_event: ScheduleEvent | None = None,
        intent_arguments: tuple[object, ...] = (),
    ) -> ScheduleEvent:
        operation_id = validate_schedule_identifier(operation_id, "operation_id")
        if source_event is None:
            raise PreCalendarActionError("Sandbox calendar source intent is missing.")
        event_json = self._encode_event(delivered)
        fingerprint = sha256(
            json.dumps(
                [
                    action,
                    json.loads(self._encode_event(source_event)),
                    intent_arguments,
                    json.loads(event_json),
                ],
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()
        connection = self._database.connection
        self._begin()
        try:
            effect = connection.execute(
                "SELECT fingerprint, action, event_json FROM sandbox_calendar_effects "
                "WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()
            intent = connection.execute(
                "SELECT fingerprint FROM sandbox_calendar_intents WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()
            if effect is not None:
                if (
                    intent is None
                    or intent[0] != fingerprint
                    or effect[0] != fingerprint
                    or effect[1] != action
                ):
                    raise ValueError(
                        "Sandbox calendar durable effect conflicts with its intent."
                    )
                replay_event = self._decode_event(effect[2])
                expected_status = {
                    "accept": ScheduleStatus.ACCEPTED,
                    "decline": ScheduleStatus.DECLINED,
                    "reschedule": ScheduleStatus.RESCHEDULE_REQUESTED,
                }.get(action)
                if (
                    expected_status is None
                    or replay_event.status != expected_status
                    or replay_event.provider_event_id is None
                ):
                    raise ValueError(
                        "Sandbox calendar durable effect conflicts with its action."
                    )
                connection.execute(
                    "UPDATE sandbox_calendar_effects SET replays = replays + 1 "
                    "WHERE operation_id = ?",
                    (operation_id,),
                )
                connection.commit()
                return replay_event
            if intent is None:
                connection.execute(
                    "INSERT INTO sandbox_calendar_intents VALUES (?, ?)",
                    (operation_id, fingerprint),
                )
            elif intent[0] != fingerprint:
                raise PreCalendarActionError(
                    "Sandbox idempotency key was reused with a different calendar intent."
                )
            attempt = connection.execute(
                "SELECT COUNT(*) FROM sandbox_calendar_attempts WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()[0] + 1
            outcome = self._plan(operation_id, attempt)
            if not isinstance(outcome, SandboxCalendarOutcome):
                raise PreCalendarActionError(
                    "Sandbox calendar outcome plan returned an invalid outcome."
                )
            connection.execute(
                "INSERT INTO sandbox_calendar_attempts VALUES (?, ?, ?)",
                (operation_id, attempt, outcome.value),
            )
            self.calls.append((action, operation_id))
            if outcome in {
                SandboxCalendarOutcome.NO_EFFECT,
                SandboxCalendarOutcome.INTERRUPTED_BEFORE_EFFECT,
            }:
                connection.commit()
                if outcome == SandboxCalendarOutcome.INTERRUPTED_BEFORE_EFFECT:
                    raise ConnectionError("Sandbox calendar connection was interrupted.")
                raise PreCalendarActionError("Sandbox provider recorded no calendar effect.")
            connection.execute(
                "INSERT INTO sandbox_calendar_effects "
                "(operation_id, fingerprint, action, event_json) VALUES (?, ?, ?, ?)",
                (operation_id, fingerprint, action, event_json),
            )
            connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        if outcome == SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT:
            raise TimeoutError("Sandbox calendar timed out after recording the effect.")
        return delivered

    def verify_calendar_action(self, operation_id: str) -> CalendarEvidence:
        operation_id = validate_schedule_identifier(operation_id, "operation_id")
        if self._database.connection.in_transaction:
            raise PreCalendarActionError(
                "Sandbox calendar evidence cannot be verified inside a transaction."
            )
        self._begin()
        try:
            connection = self._database.connection
            row = connection.execute(
                "SELECT fingerprint, action, event_json FROM sandbox_calendar_effects "
                "WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()
            intent = connection.execute(
                "SELECT fingerprint FROM sandbox_calendar_intents WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()
            attempts = connection.execute(
                "SELECT attempt_no, outcome FROM sandbox_calendar_attempts "
                "WHERE operation_id = ? ORDER BY attempt_no",
                (operation_id,),
            ).fetchall()
        finally:
            connection.rollback()
        if row is None:
            if intent is None:
                if attempts:
                    raise ValueError("Sandbox calendar attempts exist without a durable intent.")
                return CalendarEvidence(CalendarEvidenceState.ABSENT_CONFIRMED)
            if (
                not _is_sha256_hex(intent[0])
                or not _attempt_history_matches(attempts, effect_present=False)
            ):
                raise ValueError(
                    "Sandbox calendar absence conflicts with its durable attempt history."
                )
            return CalendarEvidence(CalendarEvidenceState.ABSENT_CONFIRMED)
        if (
            intent is None
            or not _is_sha256_hex(intent[0])
            or not _is_sha256_hex(row[0])
            or row[0] != intent[0]
            or not _attempt_history_matches(attempts, effect_present=True)
        ):
            raise ValueError(
                "Sandbox calendar evidence conflicts with its durable intent or attempt history."
            )
        expected_status = {
            "accept": ScheduleStatus.ACCEPTED,
            "decline": ScheduleStatus.DECLINED,
            "reschedule": ScheduleStatus.RESCHEDULE_REQUESTED,
        }.get(row[1])
        if expected_status is None:
            raise ValueError("Sandbox calendar evidence has an unknown action.")
        event = self._decode_event(row[2])
        if event.status != expected_status or event.provider_event_id is None:
            raise ValueError("Sandbox calendar evidence conflicts with its action.")
        return CalendarEvidence(CalendarEvidenceState.PRESENT, event)

    def effect_count(self, operation_id: str) -> int:
        return int(
            self._database.connection.execute(
                "SELECT COUNT(*) FROM sandbox_calendar_effects WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()[0]
        )

    def _begin(self) -> None:
        try:
            self._database.connection.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            raise PreCalendarActionError(
                "Sandbox calendar provider is busy; nothing was attempted."
            ) from exc

    @staticmethod
    def _encode_event(event: ScheduleEvent) -> str:
        return json.dumps(
            {
                "event_id": event.event_id,
                "candidate_id": event.candidate_id,
                "employer_name": event.employer_name,
                "event_type": event.event_type.value,
                "location": event.location,
                "start_at": event.start_at.isoformat(),
                "timezone_name": event.timezone_name,
                "status": event.status.value,
                "end_at": None if event.end_at is None else event.end_at.isoformat(),
                "provider_event_id": event.provider_event_id,
                "application_id": event.application_id,
                "version": event.version,
                "created_at": event.created_at.isoformat(),
                "updated_at": event.updated_at.isoformat(),
            },
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )

    @staticmethod
    def _decode_event(encoded: str) -> ScheduleEvent:
        """Strictly decode one bounded, canonical-shape calendar effect snapshot."""
        if not isinstance(encoded, str):
            raise ValueError("Sandbox calendar evidence is malformed.")
        try:
            if (
                len(encoded) > _MAX_CALENDAR_EVENT_SNAPSHOT_BYTES
                or len(encoded.encode("utf-8")) > _MAX_CALENDAR_EVENT_SNAPSHOT_BYTES
            ):
                raise ValueError("Sandbox calendar evidence is oversized.")
            _require_flat_json_object(encoded)
            value = json.loads(
                encoded,
                object_pairs_hook=_unique_json_object,
                parse_constant=_reject_non_finite_json_constant,
            )
            if (
                not isinstance(value, dict)
                or set(value) != _CALENDAR_EVENT_SNAPSHOT_FIELDS
            ):
                raise ValueError("Sandbox calendar evidence has an unexpected schema.")
            for field in _CALENDAR_EVENT_TEXT_FIELDS:
                if not isinstance(value[field], str):
                    raise ValueError(f"Sandbox calendar evidence field {field} is malformed.")
            for field in _CALENDAR_EVENT_NULLABLE_TEXT_FIELDS:
                if value[field] is not None and not isinstance(value[field], str):
                    raise ValueError(f"Sandbox calendar evidence field {field} is malformed.")
            version = value["version"]
            if (
                not isinstance(version, int)
                or isinstance(version, bool)
                or not 1 <= version <= _MAX_SQLITE_INTEGER
            ):
                raise ValueError("Sandbox calendar evidence version is malformed.")
            raw_end = value["end_at"]
            return ScheduleEvent(
                event_id=value["event_id"],
                candidate_id=value["candidate_id"],
                employer_name=value["employer_name"],
                event_type=ScheduleEventType(value["event_type"]),
                location=value["location"],
                start_at=datetime.fromisoformat(value["start_at"]),
                timezone_name=value["timezone_name"],
                status=ScheduleStatus(value["status"]),
                end_at=None if raw_end is None else datetime.fromisoformat(raw_end),
                provider_event_id=value["provider_event_id"],
                application_id=value["application_id"],
                version=version,
                created_at=datetime.fromisoformat(value["created_at"]),
                updated_at=datetime.fromisoformat(value["updated_at"]),
            )
        except (KeyError, TypeError, ValueError, OverflowError, UnicodeError, RecursionError) as exc:
            raise ValueError("Sandbox calendar evidence is malformed.") from exc
