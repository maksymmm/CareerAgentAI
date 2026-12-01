"""SQLite read-only operational probe for bounded failed and stuck durable work."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from career_agent_ai.application.observability.models import (
    OperationalIssue,
    OperationalSeverity,
)
from career_agent_ai.application.observability.structured_logging import redact_text
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase


_DEFAULT_MAX_ITEMS = 100
_MAX_ITEMS_LIMIT = 500


class SQLiteOperationalProbe:
    """Inspect bounded SQLite state without changing workflow or action status."""

    def __init__(
        self,
        database: SQLiteDatabase,
        *,
        max_items: int = _DEFAULT_MAX_ITEMS,
    ) -> None:
        if (
            not isinstance(max_items, int)
            or isinstance(max_items, bool)
            or not 1 <= max_items <= _MAX_ITEMS_LIMIT
        ):
            raise ValueError(f"max_items must be between 1 and {_MAX_ITEMS_LIMIT}.")
        self._database = database
        self._max_items = max_items

    def inspect(
        self, *, now: datetime, stale_after_seconds: int
    ) -> tuple[OperationalIssue, ...]:
        """Return deterministic issues and an internal truncation marker."""
        if not isinstance(now, datetime):
            raise TypeError("now must be a datetime.")
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("now must be timezone-aware.")
        if (
            not isinstance(stale_after_seconds, int)
            or isinstance(stale_after_seconds, bool)
            or stale_after_seconds < 1
        ):
            raise ValueError("stale_after_seconds must be a positive integer.")
        now_utc = now.astimezone(timezone.utc)
        cutoff = now_utc - timedelta(seconds=stale_after_seconds)
        action_issues, action_truncated = self._external_action_issues(cutoff)
        loop_issues, loop_truncated = self._career_loop_issues(cutoff, now_utc)
        issues = [*action_issues, *loop_issues]
        issues.sort(
            key=lambda item: (
                item.severity.value,
                item.issue_type,
                item.updated_at,
                item.entity_id,
            )
        )
        truncated = action_truncated or loop_truncated or len(issues) > self._max_items
        visible = issues[: self._max_items]
        if truncated:
            visible.append(
                OperationalIssue(
                    issue_type="operational_scan_truncated",
                    entity_id="scan",
                    severity=OperationalSeverity.WARNING,
                    updated_at=now_utc,
                    details={"limit": self._max_items},
                )
            )
        return tuple(visible)

    def _external_action_issues(
        self, cutoff: datetime
    ) -> tuple[list[OperationalIssue], bool]:
        if not self._table_exists("external_action_operations"):
            return [], False
        rows = self._database.connection.execute(
            """
            SELECT operation_id, action_type, status, error, updated_at
            FROM external_action_operations
            WHERE status IN ('failed', 'reconciliation_required')
               OR (
                    status IN ('in_progress', 'prepared')
                    AND (
                        julianday(updated_at) < julianday(?)
                        OR julianday(updated_at) IS NULL
                    )
               )
            ORDER BY julianday(updated_at), operation_id
            LIMIT ?
            """,
            (cutoff.isoformat(), self._max_items + 1),
        ).fetchall()
        truncated = len(rows) > self._max_items
        issues: list[OperationalIssue] = []
        for operation_id, action_type, status, error, raw_updated in rows[: self._max_items]:
            updated = self._parse_timestamp(raw_updated, "external action")
            if status == "reconciliation_required":
                issue_type = "external_action_reconciliation_required"
                severity = OperationalSeverity.ERROR
            elif status == "failed":
                issue_type = "external_action_failed"
                severity = OperationalSeverity.ERROR
            elif status == "in_progress":
                issue_type = "external_action_stuck_in_progress"
                severity = OperationalSeverity.ERROR
            else:
                issue_type = "external_action_stale_prepared"
                severity = OperationalSeverity.WARNING
            issues.append(
                OperationalIssue(
                    issue_type=issue_type,
                    entity_id=str(operation_id),
                    severity=severity,
                    updated_at=updated,
                    details={
                        "action_type": str(action_type),
                        "status": str(status),
                        "error": None if error is None else redact_text(str(error))[:1000],
                    },
                )
            )
        return issues, truncated

    def _career_loop_issues(
        self, cutoff: datetime, now: datetime
    ) -> tuple[list[OperationalIssue], bool]:
        if not self._table_exists("autonomous_career_loops"):
            return [], False
        rows = self._database.connection.execute(
            """
            SELECT run_id, payload_json, updated_at,
                   execution_claim_owner, execution_claim_expires_at
            FROM autonomous_career_loops
            WHERE phase = 'failed'
               OR (
                    phase != 'complete'
                    AND (
                        (
                            execution_claim_owner IS NOT NULL
                            AND (
                                execution_claim_expires_at IS NULL
                                OR julianday(execution_claim_expires_at) IS NULL
                                OR julianday(execution_claim_expires_at) <= julianday(?)
                            )
                        )
                        OR (
                            (
                                julianday(updated_at) < julianday(?)
                                OR julianday(updated_at) IS NULL
                            )
                            AND (
                                execution_claim_owner IS NULL
                                OR execution_claim_expires_at IS NULL
                                OR julianday(execution_claim_expires_at) IS NULL
                                OR julianday(execution_claim_expires_at) <= julianday(?)
                            )
                        )
                    )
               )
            ORDER BY julianday(updated_at), run_id
            LIMIT ?
            """,
            (now.isoformat(), cutoff.isoformat(), now.isoformat(), self._max_items + 1),
        ).fetchall()
        truncated = len(rows) > self._max_items
        issues: list[OperationalIssue] = []
        for (
            run_id,
            raw_payload,
            raw_updated,
            claim_owner,
            raw_claim_expiry,
        ) in rows[: self._max_items]:
            updated = self._parse_timestamp(raw_updated, "career loop")
            claim_expiry = (
                None
                if raw_claim_expiry is None
                else self._parse_timestamp(
                    raw_claim_expiry, "career loop execution lease"
                )
            )
            active_claim = (
                claim_owner is not None
                and claim_expiry is not None
                and claim_expiry > now
            )
            expired_claim = claim_owner is not None and (
                claim_expiry is None or claim_expiry <= now
            )
            try:
                payload = json.loads(raw_payload)
            except (TypeError, json.JSONDecodeError) as exc:
                raise ValueError(
                    "Persisted autonomous-loop observability data is malformed."
                ) from exc
            if not isinstance(payload, dict):
                raise ValueError(
                    "Persisted autonomous-loop observability payload must be an object."
                )
            phase = payload.get("phase")
            if not isinstance(phase, str):
                raise ValueError(
                    "Persisted autonomous-loop observability phase is malformed."
                )
            pending = payload.get("pending_human_action")
            if phase == "failed":
                issues.append(
                    OperationalIssue(
                        issue_type="career_loop_failed",
                        entity_id=str(run_id),
                        severity=OperationalSeverity.ERROR,
                        updated_at=updated,
                        details={
                            "phase": phase,
                            "error": (
                                None
                                if payload.get("last_error") is None
                                else redact_text(str(payload.get("last_error")))[:1000]
                            ),
                        },
                    )
                )
            elif expired_claim:
                details: dict[str, object] = {
                    "phase": phase,
                    "lease_state": (
                        "missing_expiry" if claim_expiry is None else "expired"
                    ),
                }
                if claim_expiry is not None:
                    details["lease_expires_at"] = claim_expiry.isoformat()
                issues.append(
                    OperationalIssue(
                        issue_type="candidate_execution_lease_expired",
                        entity_id=str(run_id),
                        severity=OperationalSeverity.ERROR,
                        updated_at=updated,
                        details=details,
                    )
                )
            elif (
                phase != "complete"
                and pending is None
                and updated < cutoff
                and not active_claim
            ):
                issues.append(
                    OperationalIssue(
                        issue_type="career_loop_stuck",
                        entity_id=str(run_id),
                        severity=OperationalSeverity.WARNING,
                        updated_at=updated,
                        details={"phase": phase},
                    )
                )
        return issues, truncated

    def _table_exists(self, table: str) -> bool:
        row = self._database.connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table,),
        ).fetchone()
        return row is not None

    @staticmethod
    def _parse_timestamp(value: object, entity: str) -> datetime:
        if not isinstance(value, str):
            raise ValueError(f"Persisted {entity} timestamp must be text.")
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(f"Persisted {entity} timestamp is malformed.") from exc
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError(f"Persisted {entity} timestamp must be timezone-aware.")
        return parsed.astimezone(timezone.utc)
