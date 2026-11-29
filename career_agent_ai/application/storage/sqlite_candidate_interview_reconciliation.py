"""Read-only, owner-scoped candidate interview reconciliation context."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit

from career_agent_ai.application.career.autonomous_loop_models import (
    CareerLoopPhase,
    HumanActionKind,
    validate_loop_identifier,
)
from career_agent_ai.application.career.autonomous_loop_repository import (
    CareerLoopConflictError,
)
from career_agent_ai.application.external_actions.external_action_operation import (
    ExternalActionOperation,
    ExternalActionStatus,
)
from career_agent_ai.application.scheduling.models import (
    HumanScheduleView,
    ScheduleStatus,
    validate_schedule_identifier,
)
from career_agent_ai.application.storage.sqlite_career_loop_repository import (
    SQLiteCareerLoopRepository,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_scheduling_repository import (
    SQLiteSchedulingRepository,
)


class SQLiteCandidateInterviewReconciliationProjection:
    """Expose one exact pending interview intent without writes or provider I/O."""

    _EVENT_COLUMNS = (
        "event_id, candidate_id, employer_name, event_type, location, "
        "start_at, start_epoch_us, end_at, end_epoch_us, timezone_name, "
        "status, provider_event_id, application_id, version, created_at, "
        "updated_at, active_action_operation_id"
    )
    _SOURCE_KEYS = {
        "event_id",
        "event_version",
        "event_start_at",
        "event_end_at",
        "event_timezone_name",
        "event_status",
    }

    def __init__(self, database_path: str) -> None:
        self._database_path = database_path

    def get_snapshot(self, run_id: str, *, user_id: str) -> dict[str, Any]:
        """Return a consistent, allowlisted snapshot after checking SQL ownership."""
        identifier = validate_loop_identifier(run_id, "run_id", maximum=200)
        owner = validate_schedule_identifier(user_id, "user_id")
        database = self._open_read_only_database(self._database_path)
        connection = database.connection
        try:
            connection.execute("BEGIN")
            run_row = connection.execute(
                """
                SELECT owner_user_id, payload_json, version
                FROM autonomous_career_loops
                WHERE run_id = ?
                """,
                (identifier,),
            ).fetchone()
            if run_row is None or run_row[0] != owner:
                raise KeyError("Candidate interview reconciliation not found.")

            try:
                state = SQLiteCareerLoopRepository._deserialize(
                    self._load_object(run_row[1], "candidate run"),
                    storage_version=run_row[2],
                )
            except (TypeError, ValueError, KeyError) as exc:
                raise CareerLoopConflictError(
                    "Candidate interview reconciliation state is inconsistent."
                ) from exc
            if state.run_id != identifier or state.request.user_id != owner:
                raise KeyError("Candidate interview reconciliation not found.")

            pending = state.pending_human_action
            approved = state.approved_human_action
            if (
                state.phase != CareerLoopPhase.INTERVIEW_RECONCILIATION
                or pending is None
                or pending.kind != HumanActionKind.RECONCILE_INTERVIEW_RESPONSE
                or approved is None
                or approved.kind != HumanActionKind.APPROVE_INTERVIEW
            ):
                raise CareerLoopConflictError(
                    "Candidate interview reconciliation is no longer available."
                )

            pending_details = pending.details
            operation_id = pending_details.get("operation_id")
            event_id = pending_details.get("event_id")
            if (
                not isinstance(operation_id, str)
                or not isinstance(event_id, str)
                or validate_schedule_identifier(operation_id, "operation_id") != operation_id
                or validate_schedule_identifier(event_id, "event_id") != event_id
                or state.request.schedule_event_id != event_id
            ):
                raise CareerLoopConflictError(
                    "Candidate interview reconciliation identity is inconsistent."
                )

            operation_row = connection.execute(
                """
                SELECT operation_id, action_type, payload_json, status, result_json,
                       error, created_at, updated_at
                FROM external_action_operations
                WHERE operation_id = ?
                """,
                (operation_id,),
            ).fetchone()
            if operation_row is None:
                raise CareerLoopConflictError(
                    "Candidate interview reconciliation operation is missing."
                )
            operation = self._operation_from_row(operation_row)
            if (
                operation.operation_id != operation_id
                or operation.action_type != "calendar.accept"
                or operation.status != ExternalActionStatus.RECONCILIATION_REQUIRED
                or set(operation.payload) != self._SOURCE_KEYS
                or operation.payload.get("event_id") != event_id
            ):
                raise CareerLoopConflictError(
                    "Candidate interview reconciliation operation is inconsistent."
                )

            event_row = connection.execute(
                "SELECT " + self._EVENT_COLUMNS + """
                FROM scheduling_events
                WHERE candidate_id = ? AND event_id = ?
                """,
                (owner, event_id),
            ).fetchone()
            if event_row is None:
                raise KeyError("Candidate interview reconciliation not found.")
            try:
                event = SQLiteSchedulingRepository._event_from_row(event_row[:16])
            except (IndexError, TypeError, ValueError) as exc:
                raise CareerLoopConflictError(
                    "Candidate interview reconciliation event is malformed."
                ) from exc
            active_operation_id = event_row[16]
            if (
                event.candidate_id != owner
                or (
                    event.application_id is not None
                    and event.application_id != state.application_id
                )
            ):
                raise CareerLoopConflictError(
                    "Candidate interview reconciliation ownership is inconsistent."
                )

            payload = operation.payload
            source_version = payload.get("event_version")
            source_start = payload.get("event_start_at")
            source_end = payload.get("event_end_at")
            source_timezone = payload.get("event_timezone_name")
            source_status_raw = payload.get("event_status")
            if (
                type(source_version) is not int
                or source_version < 1
                or not isinstance(source_start, str)
                or not (source_end is None or isinstance(source_end, str))
                or not isinstance(source_timezone, str)
                or not isinstance(source_status_raw, str)
            ):
                raise CareerLoopConflictError(
                    "Candidate interview source snapshot is malformed."
                )
            try:
                source_status = ScheduleStatus(source_status_raw)
            except ValueError as exc:
                raise CareerLoopConflictError(
                    "Candidate interview source status is malformed."
                ) from exc
            if source_status not in {
                ScheduleStatus.PROPOSED,
                ScheduleStatus.RESCHEDULE_REQUESTED,
            }:
                raise CareerLoopConflictError(
                    "Candidate interview source status is not actionable."
                )
            if (
                event.start_at.isoformat() != source_start
                or (None if event.end_at is None else event.end_at.isoformat()) != source_end
                or event.timezone_name != source_timezone
            ):
                raise CareerLoopConflictError(
                    "Candidate interview slot changed after approval."
                )

            if (
                event.version == source_version
                and event.status == source_status
                and active_operation_id == operation_id
            ):
                event_transitioned = False
            elif (
                event.version == source_version + 1
                and event.status == ScheduleStatus.ACCEPTED
                and active_operation_id is None
            ):
                event_transitioned = True
            else:
                raise CareerLoopConflictError(
                    "Candidate interview event and active operation pointer disagree."
                )

            view = HumanScheduleView.from_event(event)
            approved_details = approved.details
            expected_approval = {
                "event_id": event.event_id,
                "employer": event.employer_name,
                "event_type": event.event_type.value,
                "location": event.location,
                "local_date": view.local_date,
                "local_start_time": view.local_start_time,
                "local_end_date": view.local_end_date,
                "local_end_time": view.local_end_time,
                "timezone": view.timezone_name,
                "utc_offset": view.utc_offset,
                "end_utc_offset": view.end_utc_offset,
                "status": source_status.value,
            }
            if any(
                approved_details.get(key) != value
                for key, value in expected_approval.items()
            ):
                raise CareerLoopConflictError(
                    "Candidate-approved interview details no longer match the source."
                )
            expected_pending = {
                "operation_id": operation_id,
                "event_id": event.event_id,
                "employer": event.employer_name,
                "local_date": view.local_date,
                "local_start_time": view.local_start_time,
                "timezone": view.timezone_name,
            }
            if any(
                pending_details.get(key) != value
                for key, value in expected_pending.items()
            ):
                raise CareerLoopConflictError(
                    "Pending interview reconciliation details are inconsistent."
                )

            event_view = asdict(view)
            event_view["event_type"] = event.event_type.value
            event_view["status"] = event.status.value
            event_view["state_version"] = event.version
            event_view["start_at"] = event.start_at.isoformat()
            event_view["end_at"] = (
                None if event.end_at is None else event.end_at.isoformat()
            )
            return {
                "schema_version": 1,
                "run_id": state.run_id,
                "state_version": state.version,
                "action_kind": "calendar.accept",
                "event_transitioned": event_transitioned,
                "event": event_view,
                "source_event": {
                    "state_version": source_version,
                    "status": source_status.value,
                    "start_at": source_start,
                    "end_at": source_end,
                    "timezone_name": source_timezone,
                },
            }
        finally:
            if connection.in_transaction:
                connection.rollback()
            database.close()

    @staticmethod
    def _read_only_filesystem_path(path: str) -> Path:
        if path.startswith("file:"):
            parsed = urlsplit(path)
            if parsed.scheme != "file" or parsed.netloc not in {"", "localhost"}:
                raise CareerLoopConflictError(
                    "Candidate interview reconciliation requires a local SQLite path."
                )
            if any(
                key == "mode" and value == "memory"
                for key, value in parse_qsl(parsed.query, keep_blank_values=True)
            ):
                raise CareerLoopConflictError(
                    "Candidate interview reconciliation requires durable SQLite storage."
                )
            filename = unquote(parsed.path)
        else:
            filename = path
        if not filename or filename == ":memory:":
            raise CareerLoopConflictError(
                "Candidate interview reconciliation requires durable SQLite storage."
            )
        return Path(filename).absolute()

    @classmethod
    def _open_read_only_database(cls, path: str) -> SQLiteDatabase:
        filesystem_path = cls._read_only_filesystem_path(path)
        if filesystem_path.is_file():
            try:
                with filesystem_path.open("rb") as stream:
                    header = stream.read(20)
            except OSError:
                header = b""
            if (
                header[:16] == b"SQLite format 3\x00"
                and len(header) >= 20
                and 2 in header[18:20]
            ):
                # SQLite may create/update -shm even with mode=ro. Reject WAL
                # before connecting; immutable=1 could expose a stale snapshot.
                raise CareerLoopConflictError(
                    "Read-only candidate interview reconciliation does not support WAL-mode databases."
                )
        # Rebuild a plain local path so caller-supplied URI flags such as
        # immutable=1 cannot bypass normal locking or ignore current WAL state.
        database = SQLiteDatabase.open_read_only(str(filesystem_path))
        try:
            database.connection.execute("PRAGMA query_only = ON")
            if database.connection.execute("PRAGMA query_only").fetchone() != (1,):
                raise CareerLoopConflictError(
                    "Candidate interview reconciliation could not enable query-only mode."
                )
            return database
        except Exception:
            database.close()
            raise

    @classmethod
    def _operation_from_row(cls, row: tuple[Any, ...]) -> ExternalActionOperation:
        try:
            payload = cls._load_object(row[2], "external-action payload")
            result = (
                None
                if row[4] is None
                else cls._load_object(row[4], "external-action result")
            )
            return ExternalActionOperation(
                operation_id=row[0],
                action_type=row[1],
                payload=payload,
                status=ExternalActionStatus(row[3]),
                result=result,
                error=row[5],
                created_at=datetime.fromisoformat(row[6]),
                updated_at=datetime.fromisoformat(row[7]),
            )
        except (IndexError, TypeError, ValueError, KeyError) as exc:
            raise CareerLoopConflictError(
                "Candidate interview reconciliation operation is malformed."
            ) from exc

    @staticmethod
    def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Persisted JSON contains duplicate object members.")
            result[key] = value
        return result

    @classmethod
    def _load_object(cls, encoded: str, field: str) -> dict[str, Any]:
        try:
            value = json.loads(
                encoded,
                object_pairs_hook=cls._unique_object,
                parse_constant=lambda token: (_ for _ in ()).throw(
                    ValueError(f"Invalid JSON constant: {token}.")
                ),
            )
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise CareerLoopConflictError(
                f"Persisted {field} is malformed."
            ) from exc
        if not isinstance(value, dict):
            raise CareerLoopConflictError(
                f"Persisted {field} must be a JSON object."
            )
        return value
