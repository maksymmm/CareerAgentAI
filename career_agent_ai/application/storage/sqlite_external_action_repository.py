from __future__ import annotations

import json
import sqlite3
from hashlib import sha256
from datetime import datetime, timezone
from typing import Any, Mapping

from career_agent_ai.application.external_actions.external_action_operation import (
    ExternalActionOperation,
    ExternalActionStatus,
)
from career_agent_ai.application.external_actions.external_action_repository import (
    ExternalActionOperationRepository,
    OperationConflictError,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.scheduling.models import validate_schedule_identifier


class SQLiteExternalActionOperationRepository(ExternalActionOperationRepository):
    """SQLite persistence with atomic lifecycle transitions and JSON validation."""

    def __init__(self, database: SQLiteDatabase) -> None:
        self._database = database
        self._create_schema()

    def create(self, operation: ExternalActionOperation) -> ExternalActionOperation:
        """Persist intent idempotently while rejecting identifier reuse."""
        if operation.status != ExternalActionStatus.PREPARED:
            raise ValueError("A new external-action operation must be prepared.")
        payload_json = self._dump(operation.payload)
        resource_id = self._resource_id(operation.action_type, operation.payload)
        identity_fingerprint = self._identity_fingerprint(
            operation.operation_id, operation.action_type, operation.payload
        )
        try:
            self._database.connection.execute(
                """
                INSERT INTO external_action_operations (
                    operation_id, action_type, payload_json, status, result_json,
                    error, created_at, updated_at, resource_id, identity_fingerprint,
                    execution_owner, execution_lease_expires_at, execution_fence
                ) VALUES (?, ?, ?, ?, NULL, NULL, ?, ?, ?, ?, NULL, NULL, 0)
                """,
                (
                    operation.operation_id,
                    operation.action_type,
                    payload_json,
                    operation.status.value,
                    operation.created_at.isoformat(),
                    operation.updated_at.isoformat(),
                    resource_id,
                    identity_fingerprint,
                ),
            )
            self._database.connection.commit()
            return operation
        except sqlite3.IntegrityError:
            self._database.connection.rollback()
        except Exception:
            self._database.connection.rollback()
            raise
        existing = self.get(operation.operation_id)
        if (
            existing is None
            or existing.action_type != operation.action_type
            or dict(existing.payload) != dict(operation.payload)
        ):
            raise OperationConflictError(
                "operation_id is already bound to a different external-action intent."
            )
        return existing

    def get(self, operation_id: str) -> ExternalActionOperation | None:
        """Load and strictly validate one persisted operation."""
        normalized = operation_id.strip()
        if not normalized:
            raise ValueError("operation_id must not be empty.")
        row = self._database.connection.execute(
            """
            SELECT operation_id, action_type, payload_json, status, result_json,
                   error, created_at, updated_at, execution_owner,
                   execution_lease_expires_at, execution_fence
            FROM external_action_operations WHERE operation_id = ?
            """,
            (normalized,),
        ).fetchone()
        if row is None:
            return None
        try:
            payload = self._load_object(row[2], "payload_json")
            result = None if row[4] is None else self._load_object(row[4], "result_json")
            return ExternalActionOperation(
                operation_id=row[0],
                action_type=row[1],
                payload=payload,
                status=ExternalActionStatus(row[3]),
                result=result,
                error=row[5],
                created_at=datetime.fromisoformat(row[6]),
                updated_at=datetime.fromisoformat(row[7]),
                execution_owner=row[8],
                execution_lease_expires_at=(
                    None if row[9] is None else datetime.fromisoformat(row[9])
                ),
                execution_fence=row[10],
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError("Persisted external-action operation is malformed.") from exc

    def transition(
        self,
        operation_id: str,
        expected_status: ExternalActionStatus,
        status: ExternalActionStatus,
        *,
        result: Mapping[str, Any] | None = None,
        error: str | None = None,
    ) -> ExternalActionOperation:
        """Atomically transition one operation using compare-and-swap semantics."""
        self._validate_transition(expected_status, status, result, error)
        result_json = None if result is None else self._dump(result)
        cursor = self._database.connection.execute(
            """
            UPDATE external_action_operations
            SET status = ?, result_json = ?, error = ?, updated_at = ?,
                execution_owner = NULL, execution_lease_expires_at = NULL
            WHERE operation_id = ? AND status = ?
              AND (status != 'in_progress' OR (
                  execution_owner IS NULL AND execution_lease_expires_at IS NULL
              ))
            """,
            (
                status.value,
                result_json,
                error,
                datetime.now(timezone.utc).isoformat(),
                operation_id,
                expected_status.value,
            ),
        )
        try:
            self._database.connection.commit()
        except Exception:
            self._database.connection.rollback()
            raise
        if cursor.rowcount != 1:
            raise OperationConflictError(
                "Operation is missing or no longer has the expected status."
            )
        operation = self.get(operation_id)
        if operation is None:  # Defensive: the successful update guarantees a row.
            raise OperationConflictError("Operation disappeared after transition.")
        return operation

    def claim_execution(
        self,
        operation_id: str,
        owner: str,
        lease_expires_at: datetime,
    ) -> ExternalActionOperation:
        """Claim a prepared intent and increment its monotonic fencing token."""
        if not isinstance(owner, str) or not owner.strip() or len(owner.strip()) > 128:
            raise ValueError("owner must contain 1 to 128 characters.")
        if (
            not isinstance(lease_expires_at, datetime)
            or lease_expires_at.tzinfo is None
            or lease_expires_at.utcoffset() is None
        ):
            raise ValueError("lease_expires_at must be timezone-aware.")
        now = datetime.now(timezone.utc)
        expiry = lease_expires_at.astimezone(timezone.utc)
        if expiry <= now:
            raise ValueError("lease_expires_at must be in the future.")
        cursor = self._database.connection.execute(
            """
            UPDATE external_action_operations
            SET status = ?, result_json = NULL, error = NULL,
                execution_owner = ?, execution_lease_expires_at = ?,
                execution_fence = execution_fence + 1, updated_at = ?
            WHERE operation_id = ? AND status = ?
              AND execution_fence >= 0
              AND execution_fence < 9223372036854775807
            """,
            (
                ExternalActionStatus.IN_PROGRESS.value,
                owner.strip(),
                expiry.isoformat(),
                now.isoformat(),
                operation_id,
                ExternalActionStatus.PREPARED.value,
            ),
        )
        try:
            self._database.connection.commit()
        except Exception:
            self._database.connection.rollback()
            raise
        if cursor.rowcount != 1:
            raise OperationConflictError(
                "Operation is missing or is no longer prepared for execution."
            )
        operation = self.get(operation_id)
        if operation is None:
            raise OperationConflictError("Operation disappeared after execution claim.")
        return operation

    def renew_execution_lease(
        self,
        operation_id: str,
        owner: str,
        fencing_token: int,
        lease_expires_at: datetime,
    ) -> bool:
        """Renew a live lease using a connection owned by the heartbeat thread."""
        if (
            not isinstance(owner, str)
            or not owner.strip()
            or isinstance(fencing_token, bool)
            or not isinstance(fencing_token, int)
            or fencing_token < 1
        ):
            raise ValueError("A valid owner and positive fencing token are required.")
        if (
            not isinstance(lease_expires_at, datetime)
            or lease_expires_at.tzinfo is None
            or lease_expires_at.utcoffset() is None
        ):
            raise ValueError("lease_expires_at must be timezone-aware.")
        if self._database.is_memory:
            return False
        now = datetime.now(timezone.utc)
        expiry = lease_expires_at.astimezone(timezone.utc)
        if expiry <= now:
            raise ValueError("lease_expires_at must be in the future.")
        heartbeat_database = SQLiteDatabase(self._database.path)
        try:
            cursor = heartbeat_database.connection.execute(
                """
                UPDATE external_action_operations
                SET execution_lease_expires_at = ?, updated_at = ?
                WHERE operation_id = ? AND status = ? AND execution_owner = ?
                  AND execution_fence = ?
                  AND julianday(execution_lease_expires_at) > julianday(?)
                """,
                (
                    expiry.isoformat(),
                    now.isoformat(),
                    operation_id,
                    ExternalActionStatus.IN_PROGRESS.value,
                    owner,
                    fencing_token,
                    now.isoformat(),
                ),
            )
            heartbeat_database.connection.commit()
            return cursor.rowcount == 1
        finally:
            heartbeat_database.close()

    def finish_execution(
        self,
        operation_id: str,
        owner: str,
        fencing_token: int,
        status: ExternalActionStatus,
        *,
        result: Mapping[str, Any] | None = None,
        error: str | None = None,
    ) -> ExternalActionOperation:
        """Commit an outcome only for the current owner before its lease expires."""
        if (
            not isinstance(owner, str)
            or not owner.strip()
            or isinstance(fencing_token, bool)
            or not isinstance(fencing_token, int)
            or fencing_token < 1
        ):
            raise ValueError("A valid owner and positive fencing token are required.")
        if status not in {
            ExternalActionStatus.SUCCEEDED,
            ExternalActionStatus.FAILED,
            ExternalActionStatus.RECONCILIATION_REQUIRED,
        }:
            raise ValueError("Execution may finish only in a terminal or reconciliation state.")
        if status == ExternalActionStatus.SUCCEEDED and result is None:
            raise ValueError("A succeeded operation requires a result.")
        if status in {
            ExternalActionStatus.FAILED,
            ExternalActionStatus.RECONCILIATION_REQUIRED,
        } and not error:
            raise ValueError("A failed or ambiguous operation requires an error.")
        if status != ExternalActionStatus.SUCCEEDED and result is not None:
            raise ValueError("Only a succeeded operation may persist a result.")
        result_json = None if result is None else self._dump(result)
        now = datetime.now(timezone.utc)
        cursor = self._database.connection.execute(
            """
            UPDATE external_action_operations
            SET status = ?, result_json = ?, error = ?, updated_at = ?,
                execution_owner = NULL, execution_lease_expires_at = NULL
            WHERE operation_id = ? AND status = ? AND execution_owner = ?
              AND execution_fence = ?
              AND julianday(execution_lease_expires_at) > julianday(?)
            """,
            (
                status.value,
                result_json,
                error,
                now.isoformat(),
                operation_id,
                ExternalActionStatus.IN_PROGRESS.value,
                owner,
                fencing_token,
                now.isoformat(),
            ),
        )
        try:
            self._database.connection.commit()
        except Exception:
            self._database.connection.rollback()
            raise
        if cursor.rowcount != 1:
            raise OperationConflictError(
                "Execution lease expired, changed owner, or has a stale fencing token."
            )
        operation = self.get(operation_id)
        if operation is None:
            raise OperationConflictError("Operation disappeared after execution completion.")
        return operation

    def reconcile_expired_execution(
        self,
        operation_id: str,
        now: datetime,
        *,
        error: str,
    ) -> ExternalActionOperation:
        """Move only expired or legacy unleased work to reconciliation atomically."""
        if (
            not isinstance(now, datetime)
            or now.tzinfo is None
            or now.utcoffset() is None
        ):
            raise ValueError("now must be timezone-aware.")
        if not isinstance(error, str) or not error:
            raise ValueError("error must not be empty.")
        instant = now.astimezone(timezone.utc).isoformat()
        cursor = self._database.connection.execute(
            """
            UPDATE external_action_operations
            SET status = ?, error = ?, updated_at = ?,
                execution_owner = NULL, execution_lease_expires_at = NULL
            WHERE operation_id = ? AND status = ?
              AND (
                execution_owner IS NULL
                OR execution_lease_expires_at IS NULL
                OR execution_fence < 1
                OR julianday(execution_lease_expires_at) IS NULL
                OR julianday(execution_lease_expires_at) <= julianday(?)
              )
            """,
            (
                ExternalActionStatus.RECONCILIATION_REQUIRED.value,
                error[:1000],
                instant,
                operation_id,
                ExternalActionStatus.IN_PROGRESS.value,
                instant,
            ),
        )
        try:
            self._database.connection.commit()
        except Exception:
            self._database.connection.rollback()
            raise
        operation = self.get(operation_id)
        if operation is None:
            raise KeyError(f"Unknown external-action operation: {operation_id!r}")
        return operation

    def replace_prepared_payload(
        self,
        operation_id: str,
        expected_payload: Mapping[str, Any],
        payload: Mapping[str, Any],
    ) -> ExternalActionOperation:
        """Atomically replace a prepared payload using compare-and-swap semantics."""
        expected_json = self._dump(expected_payload)
        payload_json = self._dump(payload)
        action_row = self._database.connection.execute(
            "SELECT action_type, resource_id, identity_fingerprint "
            "FROM external_action_operations "
            "WHERE operation_id = ? AND status = ?",
            (operation_id, ExternalActionStatus.PREPARED.value),
        ).fetchone()
        action_type = "" if action_row is None else action_row[0]
        stored_resource_id = None if action_row is None else action_row[1]
        stored_fingerprint = None if action_row is None else action_row[2]
        expected_resource_id = self._resource_id(action_type, expected_payload)
        resource_id = self._resource_id(action_type, payload)
        expected_fingerprint = self._identity_fingerprint(
            operation_id, action_type, expected_payload
        )
        identity_fingerprint = self._identity_fingerprint(
            operation_id, action_type, payload
        )
        if (
            expected_resource_id != resource_id
            or expected_fingerprint != identity_fingerprint
            or stored_resource_id != expected_resource_id
            or stored_fingerprint != expected_fingerprint
        ):
            raise ValueError("A prepared calendar operation identity is inconsistent or changed.")
        cursor = self._database.connection.execute(
            """
            UPDATE external_action_operations
            SET payload_json = ?, resource_id = ?, identity_fingerprint = ?, updated_at = ?
            WHERE operation_id = ? AND status = ? AND payload_json = ?
              AND resource_id IS ? AND identity_fingerprint IS ?
            """,
            (
                payload_json,
                resource_id,
                identity_fingerprint,
                datetime.now(timezone.utc).isoformat(),
                operation_id,
                ExternalActionStatus.PREPARED.value,
                expected_json,
                expected_resource_id,
                expected_fingerprint,
            ),
        )
        try:
            self._database.connection.commit()
        except Exception:
            self._database.connection.rollback()
            raise
        if cursor.rowcount != 1:
            raise OperationConflictError(
                "Operation is missing, changed, or is not in prepared status."
            )
        operation = self.get(operation_id)
        if operation is None:
            raise OperationConflictError("Operation disappeared after payload update.")
        return operation

    def replace_succeeded_result(
        self,
        operation_id: str,
        result: Mapping[str, Any],
    ) -> ExternalActionOperation:
        """Atomically replace the durable result of a succeeded operation."""
        if not isinstance(result, Mapping):
            raise TypeError("result must be a mapping.")
        result_json = self._dump(result)
        cursor = self._database.connection.execute(
            """
            UPDATE external_action_operations
            SET result_json = ?, updated_at = ?
            WHERE operation_id = ? AND status = ?
            """,
            (
                result_json,
                datetime.now(timezone.utc).isoformat(),
                operation_id,
                ExternalActionStatus.SUCCEEDED.value,
            ),
        )
        try:
            self._database.connection.commit()
        except Exception:
            self._database.connection.rollback()
            raise
        if cursor.rowcount != 1:
            raise OperationConflictError(
                "Operation is missing or is not in succeeded status."
            )
        operation = self.get(operation_id)
        if operation is None:
            raise OperationConflictError("Operation disappeared after result update.")
        return operation

    def _create_schema(self) -> None:
        connection = self._database.connection
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS external_action_operations (
                operation_id TEXT PRIMARY KEY,
                action_type TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN (
                    'prepared', 'in_progress', 'succeeded', 'failed',
                    'reconciliation_required'
                )),
                result_json TEXT,
                error TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                resource_id TEXT,
                identity_fingerprint TEXT,
                execution_owner TEXT,
                execution_lease_expires_at TEXT,
                execution_fence INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        connection.execute(
            """CREATE INDEX IF NOT EXISTS idx_external_actions_status
               ON external_action_operations(status)"""
        )
        columns = {
            row[1]
            for row in connection.execute(
                "PRAGMA table_info(external_action_operations)"
            ).fetchall()
        }
        if "resource_id" not in columns:
            connection.execute(
                "ALTER TABLE external_action_operations ADD COLUMN resource_id TEXT"
            )
        if "identity_fingerprint" not in columns:
            connection.execute(
                "ALTER TABLE external_action_operations ADD COLUMN identity_fingerprint TEXT"
            )
        if "execution_owner" not in columns:
            connection.execute(
                "ALTER TABLE external_action_operations ADD COLUMN execution_owner TEXT"
            )
        if "execution_lease_expires_at" not in columns:
            connection.execute(
                "ALTER TABLE external_action_operations ADD COLUMN execution_lease_expires_at TEXT"
            )
        if "execution_fence" not in columns:
            connection.execute(
                "ALTER TABLE external_action_operations "
                "ADD COLUMN execution_fence INTEGER NOT NULL DEFAULT 0"
            )

        # Backfill every legacy calendar operation once. A malformed persisted
        # identity or a conflicting partial index must not disappear from recovery.
        legacy_rows = connection.execute(
            "SELECT operation_id, action_type, payload_json, resource_id, identity_fingerprint "
            "FROM external_action_operations "
            "WHERE action_type LIKE 'calendar.%' "
            "AND (resource_id IS NULL OR identity_fingerprint IS NULL)"
        ).fetchall()
        for operation_id, action_type, payload_json, stored_resource_id, stored_fingerprint in legacy_rows:
            payload = self._load_unique_object(payload_json, "payload_json")
            resource_id = self._resource_id(action_type, payload)
            fingerprint = self._identity_fingerprint(operation_id, action_type, payload)
            if (
                resource_id is None
                or (stored_resource_id is not None and stored_resource_id != resource_id)
                or (stored_fingerprint is not None and stored_fingerprint != fingerprint)
            ):
                raise ValueError("Persisted calendar action identity is malformed.")
            connection.execute(
                "UPDATE external_action_operations "
                "SET resource_id = ?, identity_fingerprint = ? WHERE operation_id = ?",
                (resource_id, fingerprint, operation_id),
            )

        connection.execute(
            """CREATE INDEX IF NOT EXISTS idx_external_actions_type_status
               ON external_action_operations(action_type, status)"""
        )
        connection.execute(
            """CREATE INDEX IF NOT EXISTS idx_external_actions_resource_type_status
               ON external_action_operations(resource_id, operation_id, action_type, status)"""
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS trg_external_action_identity_immutable
            BEFORE UPDATE OF resource_id, identity_fingerprint
            ON external_action_operations
            WHEN OLD.resource_id IS NOT NEW.resource_id
              OR OLD.identity_fingerprint IS NOT NEW.identity_fingerprint
            BEGIN
                SELECT RAISE(ABORT, 'external-action identity is immutable');
            END
            """
        )
        connection.commit()

    @staticmethod
    def _resource_id(action_type: str, payload: Mapping[str, Any]) -> str | None:
        """Return the indexed resource identity for a calendar operation."""
        if not action_type.startswith("calendar."):
            return None
        try:
            return validate_schedule_identifier(payload.get("event_id"), "event_id")
        except (TypeError, ValueError) as exc:
            raise ValueError("Calendar action requires a valid event_id.") from exc

    @staticmethod
    def _identity_fingerprint(
        operation_id: str, action_type: str, payload: Mapping[str, Any]
    ) -> str | None:
        """Bind a calendar ledger row to its operation and complete action intent."""
        if not action_type.startswith("calendar."):
            return None
        operation = validate_schedule_identifier(operation_id, "operation_id")
        resource_id = SQLiteExternalActionOperationRepository._resource_id(
            action_type, payload
        )
        version = payload.get("event_version")
        if not isinstance(version, int) or isinstance(version, bool) or version < 1:
            raise ValueError("Calendar action requires a positive event_version.")
        canonical = json.dumps(
            {
                "operation_id": operation,
                "action_type": action_type,
                "payload": dict(payload),
            },
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        return sha256(canonical.encode("utf-8")).hexdigest()

    @staticmethod
    def _load_unique_object(value: str, field: str) -> dict[str, Any]:
        """Load a persisted JSON object while rejecting duplicate keys and constants."""
        def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            result: dict[str, Any] = {}
            for key, item in pairs:
                if key in result:
                    raise ValueError(f"{field} contains a duplicate JSON key.")
                result[key] = item
            return result

        try:
            loaded = json.loads(
                value,
                object_pairs_hook=unique_object,
                parse_constant=lambda token: (_ for _ in ()).throw(
                    ValueError(f"Invalid JSON constant: {token}.")
                ),
            )
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError(f"{field} is malformed.") from exc
        if not isinstance(loaded, dict):
            raise ValueError(f"{field} must contain a JSON object.")
        return loaded

    @staticmethod
    def _dump(value: Mapping[str, Any]) -> str:
        try:
            return json.dumps(
                dict(value),
                ensure_ascii=False,
                separators=(",", ":"),
                allow_nan=False,
            )
        except (TypeError, ValueError) as exc:
            raise ValueError("External-action data must be JSON-serializable.") from exc

    @staticmethod
    def _load_object(value: str, field: str) -> dict[str, Any]:
        loaded = json.loads(
            value,
            parse_constant=lambda token: (_ for _ in ()).throw(
                ValueError(f"Invalid JSON constant: {token}.")
            ),
        )
        if not isinstance(loaded, dict):
            raise ValueError(f"{field} must contain a JSON object.")
        return loaded

    @staticmethod
    def _validate_transition(
        expected: ExternalActionStatus,
        status: ExternalActionStatus,
        result: Mapping[str, Any] | None,
        error: str | None,
    ) -> None:
        allowed = {
            (ExternalActionStatus.PREPARED, ExternalActionStatus.IN_PROGRESS),
            (ExternalActionStatus.IN_PROGRESS, ExternalActionStatus.SUCCEEDED),
            (ExternalActionStatus.IN_PROGRESS, ExternalActionStatus.FAILED),
            (ExternalActionStatus.IN_PROGRESS, ExternalActionStatus.RECONCILIATION_REQUIRED),
            (ExternalActionStatus.RECONCILIATION_REQUIRED, ExternalActionStatus.SUCCEEDED),
            (ExternalActionStatus.RECONCILIATION_REQUIRED, ExternalActionStatus.PREPARED),
            (ExternalActionStatus.FAILED, ExternalActionStatus.PREPARED),
        }
        if (expected, status) not in allowed:
            raise ValueError(f"Invalid external-action transition: {expected} -> {status}.")
        if status == ExternalActionStatus.SUCCEEDED and result is None:
            raise ValueError("A succeeded operation requires a result.")
        if status == ExternalActionStatus.FAILED and not error:
            raise ValueError("A failed operation requires an error.")
