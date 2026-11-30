"""Read-only, owner-scoped discovery of pending employer-withdrawal operations."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from career_agent_ai.application.external_actions.external_action_operation import (
    ExternalActionStatus,
)
from career_agent_ai.application.jobs.candidate_employer_withdrawal_identity import (
    candidate_employer_withdrawal_operation_id,
)
from career_agent_ai.application.jobs.job_application_status import JobApplicationStatus
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase


class SQLiteCandidateWithdrawalRecoveryProjection:
    """Discover owned withdrawal intents without loading foreign or provider-private data."""

    SCAN_LIMIT = 250
    _APPLICATION_STATUSES = (
        JobApplicationStatus.APPLIED,
        JobApplicationStatus.INTERVIEW,
        JobApplicationStatus.OFFER,
    )
    _OPERATION_STATUSES = frozenset({
        ExternalActionStatus.PREPARED,
        ExternalActionStatus.IN_PROGRESS,
        ExternalActionStatus.FAILED,
        ExternalActionStatus.RECONCILIATION_REQUIRED,
        ExternalActionStatus.SUCCEEDED,
    })
    _MAX_SQLITE_INTEGER = 2**63 - 1

    def __init__(self, database_path: str) -> None:
        self._database_path = database_path

    def list_page(
        self, *, user_id: str, limit: int = 25, after: str | None = None
    ) -> dict[str, Any]:
        """Return a bounded owner-only keyset page; a sparse cursor may pass hidden rows."""
        owner = self._identifier(user_id, "user_id", 200)
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("limit must be an integer between 1 and 100")
        cursor = "" if after is None else self._identifier(after, "after", 200)

        database = SQLiteDatabase.open_read_only(self._database_path)
        try:
            connection = database.connection
            # One snapshot pins application versions and operation state together.
            connection.execute("BEGIN")
            # A partial owner/application index contains only withdrawable states.
            # One globally ordered LIMIT therefore bounds the candidate scan across
            # all eligible statuses, rather than applying the cap once per status.
            candidates = connection.execute(
                """
                SELECT application_id, status, version, updated_at
                FROM job_applications
                WHERE user_id = ?
                  AND status IN ('applied', 'interview', 'offer')
                  AND application_id > ?
                ORDER BY application_id
                LIMIT ?
                """,
                (owner, cursor, self.SCAN_LIMIT + 1),
            ).fetchall()
            if len({row[0] for row in candidates}) != len(candidates):
                raise ValueError("Persisted candidate withdrawal application scan is malformed.")
            has_more_candidates = len(candidates) > self.SCAN_LIMIT
            scanned = candidates[:self.SCAN_LIMIT]

            operation_ids = [
                candidate_employer_withdrawal_operation_id(
                    owner, self._identifier(row[0], "application_id", 200)
                )
                for row in scanned
            ]
            operation_rows: dict[str, tuple[Any, ...]] = {}
            if operation_ids:
                placeholders = ",".join("?" for _ in operation_ids)
                rows = connection.execute(
                    "SELECT operation_id, action_type, payload_json, status, "
                    "result_json, updated_at "
                    "FROM external_action_operations "
                    f"WHERE operation_id IN ({placeholders})",
                    tuple(operation_ids),
                ).fetchall()
                operation_rows = {row[0]: row for row in rows}
                if len(operation_rows) != len(rows):
                    raise ValueError("Persisted candidate withdrawal operations are duplicated.")

            items: list[dict[str, Any]] = []
            submission_ids: dict[str, str] = {}
            for application_row, operation_id in zip(scanned, operation_ids):
                operation_row = operation_rows.get(operation_id)
                if operation_row is None:
                    continue
                item, provider_submission_id = self._item(
                    application_row, operation_row, expected_operation_id=operation_id
                )
                items.append(item)
                submission_ids[item["application_id"]] = provider_submission_id
            if submission_ids:
                self._validate_submission_bindings(connection, owner, submission_ids)

            has_more_items = len(items) > limit
            selected = items[:limit]
            if has_more_items:
                next_after = selected[-1]["application_id"]
            elif has_more_candidates:
                # The scan cursor may move past applications without withdrawal intents.
                next_after = scanned[-1][0]
            else:
                next_after = None
            return {"schema_version": 1, "items": selected, "next_after": next_after}
        finally:
            database.close()

    @classmethod
    def _item(
        cls,
        application_row: tuple[Any, ...],
        operation_row: tuple[Any, ...],
        *,
        expected_operation_id: str,
    ) -> tuple[dict[str, Any], str]:
        try:
            application_id = cls._identifier(application_row[0], "application_id", 200)
            application_status = JobApplicationStatus(application_row[1])
            if application_status not in cls._APPLICATION_STATUSES:
                raise ValueError("Application is not withdrawable.")
            version = application_row[2]
            if type(version) is not int or not 1 <= version <= cls._MAX_SQLITE_INTEGER:
                raise ValueError("Invalid application version.")
            cls._timestamp(application_row[3], "application updated_at")

            operation_id, action_type, payload_json, raw_status, result_json, updated_at = operation_row
            if operation_id != expected_operation_id or action_type != "application.withdraw":
                raise ValueError("Withdrawal operation identity does not match the application.")
            operation_status = ExternalActionStatus(raw_status)
            if operation_status not in cls._OPERATION_STATUSES:
                raise ValueError("Unsupported withdrawal operation status.")

            payload = cls._strict_object(payload_json, "payload_json")
            if set(payload) != {"application_id", "provider_submission_id"}:
                raise ValueError("Withdrawal payload fields are malformed.")
            if payload["application_id"] != application_id:
                raise ValueError("Withdrawal payload is bound to another application.")
            provider_submission_id = cls._identifier(
                payload["provider_submission_id"], "provider_submission_id", 1000
            )

            if operation_status is ExternalActionStatus.SUCCEEDED:
                if result_json is None:
                    raise ValueError("Succeeded withdrawal has no durable result.")
                result = cls._strict_object(result_json, "result_json")
                if set(result) != {
                    "application_id", "provider_submission_id", "provider_withdrawal_id"
                }:
                    raise ValueError("Withdrawal result fields are malformed.")
                if (
                    result["application_id"] != application_id
                    or result["provider_submission_id"] != provider_submission_id
                ):
                    raise ValueError("Withdrawal result is bound to another intent.")
                cls._identifier(result["provider_withdrawal_id"], "provider_withdrawal_id", 1000)
            elif result_json is not None:
                raise ValueError("Non-succeeded withdrawal unexpectedly contains a result.")

            updated = cls._timestamp(updated_at, "operation updated_at")
            return ({
                "application_id": application_id,
                "state_version": version,
                "application_status": application_status.value,
                "operation_status": operation_status.value,
                "action_kind": "employer_withdrawal",
                "updated_at": updated.isoformat(),
            }, provider_submission_id)
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise ValueError("Persisted candidate withdrawal recovery operation is malformed.") from exc

    @classmethod
    def _validate_submission_bindings(
        cls, connection, owner: str, expected: dict[str, str]
    ) -> None:
        """Match every withdrawal intent to the one successful linked application submission."""
        application_ids = list(expected)
        placeholders = ",".join("?" for _ in application_ids)
        rows = connection.execute(
            """
            SELECT x.application_id, COUNT(*), MIN(o.payload_json), MIN(o.result_json)
            FROM job_applications AS a
            JOIN application_external_actions AS x ON x.application_id = a.application_id
            JOIN external_action_operations AS o ON o.operation_id = x.operation_id
            WHERE a.user_id = ? AND x.application_id IN (""" + placeholders + """)
              AND o.action_type = 'application.submit' AND o.status = 'succeeded'
            GROUP BY x.application_id
            """,
            (owner, *application_ids),
        ).fetchall()
        found: dict[str, str] = {}
        try:
            for application_id, count, payload_json, result_json in rows:
                if type(count) is not int or count != 1:
                    raise ValueError("Application does not have one confirmed submission.")
                payload = cls._strict_object(payload_json, "submission payload_json")
                result = cls._strict_object(result_json, "submission result_json")
                if payload.get("application_id") != application_id:
                    raise ValueError("Submission payload is bound to another application.")
                provider_submission_id = cls._identifier(
                    result.get("provider_submission_id"), "provider_submission_id", 1000
                )
                found[application_id] = provider_submission_id
            if set(found) != set(expected) or any(
                found[application_id] != expected[application_id] for application_id in expected
            ):
                raise ValueError("Withdrawal intent is rebound from the confirmed submission.")
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise ValueError("Persisted candidate withdrawal submission binding is malformed.") from exc

    @staticmethod
    def _strict_object(raw: Any, field: str) -> dict[str, Any]:
        def unique_members(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError(f"{field} contains duplicate members.")
                result[key] = value
            return result

        loaded = json.loads(
            raw,
            object_pairs_hook=unique_members,
            parse_constant=lambda token: (_ for _ in ()).throw(
                ValueError(f"{field} contains an invalid JSON constant.")
            ),
        )
        if not isinstance(loaded, dict):
            raise ValueError(f"{field} must contain a JSON object.")
        return loaded

    @staticmethod
    def _timestamp(value: Any, field: str) -> datetime:
        if not isinstance(value, str) or len(value) > 64:
            raise ValueError(f"{field} is malformed.")
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError(f"{field} must be timezone-aware.")
        return parsed

    @staticmethod
    def _identifier(value: Any, field: str, maximum: int) -> str:
        if (
            not isinstance(value, str)
            or not value
            or value != value.strip()
            or len(value) > maximum
            or any(ord(char) < 32 or ord(char) == 127 for char in value)
            or any(0xD800 <= ord(char) <= 0xDFFF for char in value)
        ):
            raise ValueError(f"{field} must be a canonical identifier.")
        value.encode("utf-8", errors="strict")
        return value
