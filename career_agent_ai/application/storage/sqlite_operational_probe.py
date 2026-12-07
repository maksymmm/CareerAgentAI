"""SQLite read-only operational probe for failed and stuck durable work."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from career_agent_ai.application.observability.models import (
    OperationalIssue,
    OperationalSeverity,
)
from career_agent_ai.application.observability.structured_logging import redact_text
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase


class SQLiteOperationalProbe:
    """Inspect durable SQLite state without changing workflow or action status."""

    def __init__(self, database: SQLiteDatabase) -> None:
        self._database = database

    def inspect(
        self, *, now: datetime, stale_after_seconds: int
    ) -> tuple[OperationalIssue, ...]:
        """Return deterministic failed, ambiguous, and stale-work observations."""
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
        issues = [
            *self._external_action_issues(cutoff, now_utc),
            *self._career_loop_issues(cutoff, now_utc),
        ]
        return tuple(
            sorted(
                issues,
                key=lambda item: (
                    item.severity.value,
                    item.issue_type,
                    item.updated_at,
                    item.entity_id,
                ),
            )
        )

    def _external_action_issues(
        self, cutoff: datetime, now: datetime
    ) -> list[OperationalIssue]:
        if not self._table_exists("external_action_operations"):
            return []
        lease_columns = {
            "execution_owner",
            "execution_lease_expires_at",
            "execution_fence",
        }
        columns = {
            str(row[1])
            for row in self._database.connection.execute(
                "PRAGMA table_info(external_action_operations)"
            ).fetchall()
        }
        present_lease_columns = columns.intersection(lease_columns)
        if present_lease_columns and present_lease_columns != lease_columns:
            raise ValueError("Persisted external-action lease schema is incomplete.")
        has_lease_schema = present_lease_columns == lease_columns
        lease_projection = (
            "execution_owner, execution_lease_expires_at, execution_fence"
            if has_lease_schema
            else "NULL AS execution_owner, NULL AS execution_lease_expires_at, "
            "0 AS execution_fence"
        )
        rows = self._database.connection.execute(
            f"""
            SELECT operation_id, action_type, status, error, updated_at,
                   {lease_projection}
            FROM external_action_operations
            WHERE status IN ('failed', 'reconciliation_required', 'in_progress', 'prepared')
            ORDER BY updated_at, operation_id
            """
        ).fetchall()
        issues: list[OperationalIssue] = []
        for (
            operation_id,
            action_type,
            status,
            error,
            raw_updated,
            execution_owner,
            raw_lease_expiry,
            execution_fence,
        ) in rows:
            updated = self._parse_timestamp(raw_updated, "external action")
            issue_type: str | None = None
            severity: OperationalSeverity | None = None
            lease_diagnostic = False

            if status == "reconciliation_required":
                issue_type = "external_action_reconciliation_required"
                severity = OperationalSeverity.ERROR
            elif status == "failed":
                issue_type = "external_action_failed"
                severity = OperationalSeverity.ERROR
            elif status == "in_progress" and has_lease_schema:
                has_lease_metadata = (
                    execution_owner is not None
                    or raw_lease_expiry is not None
                    or execution_fence not in (None, 0)
                )
                if has_lease_metadata:
                    lease_diagnostic = True
                    if (
                        not isinstance(execution_owner, str)
                        or not execution_owner.strip()
                        or raw_lease_expiry is None
                        or isinstance(execution_fence, bool)
                        or not isinstance(execution_fence, int)
                        or execution_fence < 1
                    ):
                        issue_type = "external_action_execution_lease_invalid"
                        severity = OperationalSeverity.ERROR
                    else:
                        try:
                            lease_expiry = self._parse_timestamp(
                                raw_lease_expiry,
                                "external-action execution lease",
                            )
                        except ValueError:
                            issue_type = "external_action_execution_lease_invalid"
                            severity = OperationalSeverity.ERROR
                        else:
                            if lease_expiry <= now:
                                issue_type = "external_action_execution_lease_expired"
                                severity = OperationalSeverity.ERROR
                            else:
                                # A current durable lease outranks age-based staleness.
                                continue
                elif updated < cutoff:
                    issue_type = "external_action_stuck_in_progress"
                    severity = OperationalSeverity.ERROR
            elif updated < cutoff:
                issue_type = (
                    "external_action_stuck_in_progress"
                    if status == "in_progress"
                    else "external_action_stale_prepared"
                )
                severity = (
                    OperationalSeverity.ERROR
                    if status == "in_progress"
                    else OperationalSeverity.WARNING
                )

            if issue_type is None or severity is None:
                continue
            details = {
                "action_type": str(action_type),
                "status": str(status),
                "error": None if error is None else redact_text(str(error))[:1000],
            }
            if lease_diagnostic:
                details.update(
                    {
                        "execution_owner": execution_owner
                        if isinstance(execution_owner, str)
                        else None,
                        "execution_lease_expires_at": raw_lease_expiry
                        if isinstance(raw_lease_expiry, str)
                        else None,
                        "execution_fence": execution_fence
                        if isinstance(execution_fence, int)
                        and not isinstance(execution_fence, bool)
                        else None,
                    }
                )
            issues.append(
                OperationalIssue(
                    issue_type=issue_type,
                    entity_id=str(operation_id),
                    severity=severity,
                    updated_at=updated,
                    details=details,
                )
            )
        return issues

    def _career_loop_issues(
        self, cutoff: datetime, now: datetime
    ) -> list[OperationalIssue]:
        if not self._table_exists("autonomous_career_loops"):
            return []
        rows = self._database.connection.execute(
            """
            SELECT run_id, payload_json, updated_at,
                   execution_claim_owner, execution_claim_expires_at
            FROM autonomous_career_loops
            ORDER BY updated_at, run_id
            """
        ).fetchall()
        issues: list[OperationalIssue] = []
        for run_id, raw_payload, raw_updated, claim_owner, raw_claim_expiry in rows:
            updated = self._parse_timestamp(raw_updated, "career loop")
            claim_expiry = (
                None
                if raw_claim_expiry is None
                else self._parse_timestamp(raw_claim_expiry, "career loop execution lease")
            )
            active_claim = (
                claim_owner is not None
                and claim_expiry is not None
                and claim_expiry > now
            )
            try:
                payload = json.loads(raw_payload)
            except (TypeError, json.JSONDecodeError) as exc:
                raise ValueError("Persisted autonomous-loop observability data is malformed.") from exc
            if not isinstance(payload, dict):
                raise ValueError("Persisted autonomous-loop observability payload must be an object.")
            phase = payload.get("phase")
            if not isinstance(phase, str):
                raise ValueError("Persisted autonomous-loop observability phase is malformed.")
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
        return issues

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
