"""Durable no-network calendar provider with authoritative reconciliation evidence."""

from __future__ import annotations

import json
import re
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

_FINGERPRINT = re.compile(r"^[0-9a-f]{64}$")
_EFFECT_DIGEST_DOMAIN = b"CareerAgentAI:sandbox-calendar-effect:v1\0"
_EVENT_FIELDS = frozenset(
    {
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
    }
)
_ACTION_STATUS = {
    "accept": ScheduleStatus.ACCEPTED,
    "decline": ScheduleStatus.DECLINED,
    "reschedule": ScheduleStatus.RESCHEDULE_REQUESTED,
}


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
                event_digest TEXT, replays INTEGER NOT NULL DEFAULT 0
            )"""
        )
        self._migrate_effect_digests(connection)
        connection.commit()

    @classmethod
    def _migrate_effect_digests(cls, connection: sqlite3.Connection) -> None:
        """Add a canonical-payload digest without blessing malformed legacy rows."""
        columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(sandbox_calendar_effects)")
        }
        if "event_digest" not in columns:
            connection.execute(
                "ALTER TABLE sandbox_calendar_effects ADD COLUMN event_digest TEXT"
            )
        legacy_rows = connection.execute(
            "SELECT operation_id, event_json FROM sandbox_calendar_effects "
            "WHERE event_digest IS NULL"
        ).fetchall()
        for operation_id, event_json in legacy_rows:
            try:
                cls._decode_event(event_json)
            except (KeyError, TypeError, ValueError):
                continue
            connection.execute(
                "UPDATE sandbox_calendar_effects SET event_digest = ? "
                "WHERE operation_id = ? AND event_digest IS NULL",
                (cls._event_digest(event_json), operation_id),
            )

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
        event_digest = self._event_digest(event_json)
        connection = self._database.connection
        self._begin()
        try:
            intent = connection.execute(
                "SELECT fingerprint FROM sandbox_calendar_intents WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()
            effect = connection.execute(
                "SELECT fingerprint, action, event_json, event_digest "
                "FROM sandbox_calendar_effects WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()
            attempts = self._load_attempts(connection, operation_id)

            if intent is None:
                if effect is not None or attempts:
                    raise PreCalendarActionError(
                        "Sandbox calendar ledger contains an orphaned effect or attempt."
                    )
                connection.execute(
                    "INSERT INTO sandbox_calendar_intents VALUES (?, ?)",
                    (operation_id, fingerprint),
                )
                intent_fingerprint = fingerprint
            else:
                intent_fingerprint = intent[0]
                if (
                    not isinstance(intent_fingerprint, str)
                    or _FINGERPRINT.fullmatch(intent_fingerprint) is None
                ):
                    raise PreCalendarActionError(
                        "Sandbox calendar intent fingerprint is malformed."
                    )
                if intent_fingerprint != fingerprint:
                    raise PreCalendarActionError(
                        "Sandbox idempotency key was reused with a different calendar intent."
                    )

            if effect is not None:
                self._validate_attempts(
                    attempts, allow_empty=False, effect_present=True
                )
                replayed = self._decode_verified_effect(
                    intent_fingerprint, effect, expected_action=action
                )
                connection.execute(
                    "UPDATE sandbox_calendar_effects SET replays = replays + 1 "
                    "WHERE operation_id = ?",
                    (operation_id,),
                )
                connection.commit()
                return replayed

            self._validate_attempts(
                attempts, allow_empty=True, effect_present=False
            )
            attempt = len(attempts) + 1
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
                "(operation_id, fingerprint, action, event_json, event_digest) "
                "VALUES (?, ?, ?, ?, ?)",
                (operation_id, fingerprint, action, event_json, event_digest),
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
        """Verify intent, attempt history and canonical effect from one read snapshot."""
        operation_id = validate_schedule_identifier(operation_id, "operation_id")
        connection = self._database.connection
        if connection.in_transaction:
            raise PreCalendarActionError(
                "Sandbox calendar evidence cannot be verified inside a transaction."
            )
        try:
            connection.execute("BEGIN")
        except sqlite3.OperationalError as exc:
            raise PreCalendarActionError(
                "Sandbox calendar evidence could not be read; no conclusion was reached."
            ) from exc
        try:
            intent = connection.execute(
                "SELECT fingerprint FROM sandbox_calendar_intents WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()
            effect = connection.execute(
                "SELECT fingerprint, action, event_json, event_digest "
                "FROM sandbox_calendar_effects WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()
            attempts = self._load_attempts(connection, operation_id)

            if intent is None:
                if effect is not None or attempts:
                    raise PreCalendarActionError(
                        "Sandbox calendar ledger contains an orphaned effect or attempt."
                    )
                return CalendarEvidence(CalendarEvidenceState.ABSENT_CONFIRMED)

            intent_fingerprint = intent[0]
            if (
                not isinstance(intent_fingerprint, str)
                or _FINGERPRINT.fullmatch(intent_fingerprint) is None
            ):
                raise PreCalendarActionError(
                    "Sandbox calendar intent fingerprint is malformed."
                )
            if effect is None:
                self._validate_attempts(
                    attempts, allow_empty=False, effect_present=False
                )
                return CalendarEvidence(CalendarEvidenceState.ABSENT_CONFIRMED)

            self._validate_attempts(
                attempts, allow_empty=False, effect_present=True
            )
            event = self._decode_verified_effect(intent_fingerprint, effect)
            return CalendarEvidence(CalendarEvidenceState.PRESENT, event)
        finally:
            connection.rollback()

    @staticmethod
    def _load_attempts(
        connection: sqlite3.Connection, operation_id: str
    ) -> list[tuple[int, str]]:
        rows = connection.execute(
            "SELECT attempt_no, outcome FROM sandbox_calendar_attempts "
            "WHERE operation_id = ? ORDER BY attempt_no",
            (operation_id,),
        ).fetchall()
        return [(row[0], row[1]) for row in rows]

    @staticmethod
    def _validate_attempts(
        attempts: list[tuple[int, str]],
        *,
        allow_empty: bool,
        effect_present: bool,
    ) -> tuple[SandboxCalendarOutcome, ...]:
        if not attempts and not allow_empty:
            raise PreCalendarActionError(
                "Sandbox calendar attempt history is missing."
            )
        outcomes: list[SandboxCalendarOutcome] = []
        for expected_number, (attempt_no, raw_outcome) in enumerate(attempts, start=1):
            if type(attempt_no) is not int or attempt_no != expected_number:
                raise PreCalendarActionError(
                    "Sandbox calendar attempt history is not contiguous."
                )
            try:
                outcomes.append(SandboxCalendarOutcome(raw_outcome))
            except (TypeError, ValueError) as exc:
                raise PreCalendarActionError(
                    "Sandbox calendar attempt history contains an unknown outcome."
                ) from exc
        effect_attempts = [
            index
            for index, outcome in enumerate(outcomes)
            if outcome
            in {
                SandboxCalendarOutcome.SUCCESS,
                SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT,
            }
        ]
        if effect_present:
            if len(effect_attempts) != 1 or effect_attempts[0] != len(outcomes) - 1:
                raise PreCalendarActionError(
                    "Sandbox calendar effect conflicts with its attempt history."
                )
        elif effect_attempts:
            raise PreCalendarActionError(
                "Sandbox calendar attempt history claims an effect that is missing."
            )
        return tuple(outcomes)

    @classmethod
    def _decode_verified_effect(
        cls,
        intent_fingerprint: str,
        effect: tuple[str, str, str, str | None],
        *,
        expected_action: str | None = None,
    ) -> ScheduleEvent:
        effect_fingerprint, action, event_json, event_digest = effect
        if (
            not isinstance(effect_fingerprint, str)
            or _FINGERPRINT.fullmatch(effect_fingerprint) is None
            or effect_fingerprint != intent_fingerprint
        ):
            raise PreCalendarActionError(
                "Sandbox calendar effect fingerprint conflicts with its intent."
            )
        if action not in _ACTION_STATUS or (
            expected_action is not None and action != expected_action
        ):
            raise PreCalendarActionError("Sandbox calendar effect action is malformed.")
        if (
            not isinstance(event_json, str)
            or not isinstance(event_digest, str)
            or event_digest != cls._event_digest(event_json)
        ):
            raise PreCalendarActionError(
                "Sandbox calendar effect payload digest does not match its evidence."
            )
        try:
            event = cls._decode_event(event_json)
        except (KeyError, TypeError, ValueError) as exc:
            raise PreCalendarActionError(
                "Sandbox calendar effect payload is malformed."
            ) from exc
        if (
            event.status != _ACTION_STATUS[action]
            or event.provider_event_id is None
        ):
            raise PreCalendarActionError(
                "Sandbox calendar effect event conflicts with its recorded action."
            )
        return event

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
    def _event_digest(event_json: str) -> str:
        if not isinstance(event_json, str):
            raise TypeError("event_json must be text.")
        return sha256(_EFFECT_DIGEST_DOMAIN + event_json.encode("utf-8")).hexdigest()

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
        def unique_members(pairs: list[tuple[str, object]]) -> dict[str, object]:
            result: dict[str, object] = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("Sandbox calendar evidence has duplicate JSON keys.")
                result[key] = value
            return result

        def reject_constant(token: str) -> None:
            raise ValueError(f"Sandbox calendar evidence has invalid constant {token}.")

        if not isinstance(encoded, str):
            raise TypeError("Sandbox calendar evidence must be text.")
        value = json.loads(
            encoded,
            object_pairs_hook=unique_members,
            parse_constant=reject_constant,
        )
        if not isinstance(value, dict) or set(value) != _EVENT_FIELDS:
            raise ValueError("Sandbox calendar evidence has an invalid field set.")
        event = ScheduleEvent(
            event_id=value["event_id"],
            candidate_id=value["candidate_id"],
            employer_name=value["employer_name"],
            event_type=ScheduleEventType(value["event_type"]),
            location=value["location"],
            start_at=datetime.fromisoformat(value["start_at"]),
            timezone_name=value["timezone_name"],
            status=ScheduleStatus(value["status"]),
            end_at=(
                None
                if value["end_at"] is None
                else datetime.fromisoformat(value["end_at"])
            ),
            provider_event_id=value["provider_event_id"],
            application_id=value["application_id"],
            version=value["version"],
            created_at=datetime.fromisoformat(value["created_at"]),
            updated_at=datetime.fromisoformat(value["updated_at"]),
        )
        if SQLiteSandboxCalendarProvider._encode_event(event) != encoded:
            raise ValueError("Sandbox calendar evidence is not canonical JSON.")
        return event
