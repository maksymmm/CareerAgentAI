"""Owner-scoped candidate calendar decisions over the durable SQLite sandbox."""

from __future__ import annotations

import json
import re
from datetime import datetime
from hashlib import sha256
from typing import Any, Callable, Iterable, Mapping
from urllib.parse import parse_qsl
from zoneinfo import ZoneInfo

from career_agent_ai.application.external_actions import (
    ExternalActionService,
    ExternalActionStatus,
)
from career_agent_ai.application.external_actions.external_action_repository import (
    OperationConflictError,
)
from career_agent_ai.application.scheduling import (
    ScheduleStatus,
    SchedulingService,
)
from career_agent_ai.application.scheduling.calendar_adapter import (
    CalendarReconciliationEvidenceError,
)
from career_agent_ai.application.scheduling.models import (
    normalize_aware_datetime,
    validate_schedule_identifier,
    validate_timezone_name,
)
from career_agent_ai.application.scheduling.scheduling_repository import (
    SchedulingConflictError,
    SchedulingOperationConflict,
)
from career_agent_ai.application.storage.sqlite_candidate_schedule import (
    SQLiteCandidateSchedule,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_external_action_repository import (
    SQLiteExternalActionOperationRepository,
)
from career_agent_ai.application.storage.sqlite_sandbox_calendar_provider import (
    SandboxCalendarOutcomePlan,
    SQLiteSandboxCalendarProvider,
)
from career_agent_ai.application.storage.sqlite_scheduling_repository import (
    SQLiteSchedulingRepository,
)

_MAX_SQLITE_STATE_VERSION = (1 << 63) - 1
_ERROR_SCHEMA = {
    "type": "object",
    "required": ["error"],
    "properties": {"error": {"type": "string"}},
    "additionalProperties": False,
}


class CandidateScheduleActionWSGIApp:
    """Add strict candidate-approved calendar decisions before a delegated WSGI app."""

    PATH = "/v1/candidate/schedule-event/decision"
    MAX_BODY_BYTES = 16_384

    def __init__(
        self,
        delegate: Callable[[Mapping[str, Any], Callable[..., Any]], Iterable[bytes]],
        *,
        database_path: str,
        resolve_bearer: Callable[[str], str | None],
        outcome_plan: SandboxCalendarOutcomePlan | None = None,
    ) -> None:
        if not callable(delegate):
            raise TypeError("delegate must be callable.")
        if not isinstance(database_path, str) or not database_path:
            raise ValueError("database_path must be non-empty text.")
        if not callable(resolve_bearer):
            raise TypeError("resolve_bearer must be callable.")
        self._delegate = delegate
        self._database_path = database_path
        self._resolve_bearer = resolve_bearer
        self._outcome_plan = outcome_plan

    def __call__(
        self,
        environ: Mapping[str, Any],
        start_response: Callable[[str, list[tuple[str, str]]], Any],
    ) -> Iterable[bytes]:
        """Handle the calendar decision route and delegate all existing routes."""
        if environ.get("PATH_INFO") != self.PATH:
            return self._delegate(environ, start_response)
        if environ.get("REQUEST_METHOD") != "POST":
            return self._respond(
                start_response,
                "405 Method Not Allowed",
                {"error": "method_not_allowed"},
                [("Allow", "POST")],
            )
        if environ.get("QUERY_STRING", "") != "":
            return self._respond(
                start_response, "400 Bad Request", {"error": "invalid_request"}
            )

        authorization = environ.get("HTTP_AUTHORIZATION", "")
        scheme, separator, credentials = (
            authorization.partition(" ")
            if isinstance(authorization, str)
            else ("", "", "")
        )
        token = credentials.strip() if separator and scheme.casefold() == "bearer" else ""
        try:
            user_id = self._resolve_bearer(token) if token else None
        except Exception:
            return self._respond(
                start_response, "500 Internal Server Error", {"error": "internal_error"}
            )
        if not isinstance(user_id, str) or not user_id:
            return self._respond(
                start_response,
                "401 Unauthorized",
                {"error": "unauthorized"},
                [("WWW-Authenticate", "Bearer")],
            )
        try:
            canonical_user = validate_schedule_identifier(user_id, "user_id")
            if canonical_user != user_id:
                raise ValueError("user identity is not canonical.")
        except (TypeError, ValueError):
            return self._respond(
                start_response,
                "401 Unauthorized",
                {"error": "unauthorized"},
                [("WWW-Authenticate", "Bearer")],
            )

        media_type = str(environ.get("CONTENT_TYPE", "")).partition(";")[0]
        if media_type.strip().casefold() != "application/json":
            return self._respond(
                start_response,
                "415 Unsupported Media Type",
                {"error": "unsupported_media_type"},
            )
        try:
            payload = self._read_json(environ)
            decision = self._validate_payload(payload)
        except (TypeError, ValueError, UnicodeDecodeError, json.JSONDecodeError):
            return self._respond(
                start_response, "400 Bad Request", {"error": "invalid_request"}
            )

        event_id = decision["event_id"]
        state_version = decision["state_version"]
        try:
            # This read is only an ownership/existence gate. Version and status
            # checks belong to SchedulingService so a replay of an already-created
            # operation remains valid after its event has advanced.
            SQLiteCandidateSchedule(self._database_path).get_snapshot(
                event_id, user_id=user_id
            )
        except KeyError:
            return self._respond(
                start_response, "404 Not Found", {"error": "not_found"}
            )
        except Exception:
            return self._respond(
                start_response, "500 Internal Server Error", {"error": "internal_error"}
            )

        operation_id = self._operation_id(user_id, decision)
        database = None
        try:
            database = SQLiteDatabase(self._database_path)
            repository = SQLiteSchedulingRepository(database)
            event = repository.get(event_id)
            if event is None or event.candidate_id != user_id:
                return self._respond(
                    start_response, "404 Not Found", {"error": "not_found"}
                )
            operations = SQLiteExternalActionOperationRepository(database)
            provider = SQLiteSandboxCalendarProvider(database, self._outcome_plan)
            service = SchedulingService(
                repository,
                provider,
                ExternalActionService(
                    operations,
                    SchedulingService.action_adapter(provider, repository),
                ),
                require_provider_evidence=True,
            )
            if decision["decision"] == "accept":
                result = service.accept(
                    operation_id,
                    event_id,
                    human_approved=True,
                    expected_version=state_version,
                )
            elif decision["decision"] == "decline":
                result = service.decline(
                    operation_id,
                    event_id,
                    human_approved=True,
                    expected_version=state_version,
                )
            else:
                result = service.reschedule(
                    operation_id,
                    event_id,
                    start_at=decision["start_at"],
                    end_at=decision["end_at"],
                    timezone_name=decision["timezone_name"],
                    human_approved=True,
                    expected_version=state_version,
                )
            if result is not None:
                return self._respond(
                    start_response,
                    "200 OK",
                    {"schema_version": 1, "outcome": "completed"},
                )
            operation = service.get_operation(operation_id)
            if operation is None:
                return self._respond(
                    start_response,
                    "500 Internal Server Error",
                    {"error": "internal_error"},
                )
            if operation.status == ExternalActionStatus.RECONCILIATION_REQUIRED:
                return self._respond(
                    start_response,
                    "202 Accepted",
                    {"schema_version": 1, "outcome": "reconciliation_required"},
                )
            if operation.status == ExternalActionStatus.FAILED:
                # A stale prepared intent or a concurrent event transition is a
                # candidate conflict, not a provider failure. Reload after the
                # adapter has durably classified its no-effect outcome.
                current_event = service.get_event(event_id)
                if current_event.version != state_version:
                    return self._respond(
                        start_response, "409 Conflict", {"error": "approval_conflict"}
                    )
                return self._respond(
                    start_response,
                    "502 Bad Gateway",
                    {"error": "calendar_action_failed"},
                )
            return self._respond(
                start_response,
                "500 Internal Server Error",
                {"error": "internal_error"},
            )
        except (
            OperationConflictError,
            SchedulingOperationConflict,
            SchedulingConflictError,
            ValueError,
        ):
            return self._respond(
                start_response, "409 Conflict", {"error": "approval_conflict"}
            )
        except KeyError:
            return self._respond(
                start_response, "404 Not Found", {"error": "not_found"}
            )
        except Exception:
            return self._respond(
                start_response, "500 Internal Server Error", {"error": "internal_error"}
            )
        finally:
            if database is not None:
                database.close()

    @classmethod
    def _read_json(cls, environ: Mapping[str, Any]) -> dict[str, Any]:
        """Read one bounded, complete JSON object and reject duplicate members."""
        raw_length = environ.get("CONTENT_LENGTH")
        if (
            not isinstance(raw_length, str)
            or not raw_length
            or not raw_length.isascii()
            or not raw_length.isdecimal()
            or len(raw_length) > 6
        ):
            raise ValueError("content length is invalid.")
        length = int(raw_length)
        if not 1 <= length <= cls.MAX_BODY_BYTES:
            raise ValueError("request body length is invalid.")
        stream = environ.get("wsgi.input")
        if stream is None or not callable(getattr(stream, "read", None)):
            raise ValueError("request body is unavailable.")
        raw = stream.read(length)
        if not isinstance(raw, bytes) or len(raw) != length:
            raise ValueError("request body is incomplete.")

        def unique_members(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            result: dict[str, Any] = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("request body contains duplicate JSON members.")
                result[key] = value
            return result

        def reject_constant(_value: str) -> None:
            raise ValueError("non-finite JSON numbers are not supported.")

        value = json.loads(
            raw.decode("utf-8", errors="strict"),
            object_pairs_hook=unique_members,
            parse_constant=reject_constant,
        )
        if not isinstance(value, dict):
            raise ValueError("request body must be an object.")
        return value

    @staticmethod
    def _validate_timezone_offset(value: datetime, timezone_name: str, field: str) -> None:
        """Require the submitted wall time and numeric offset to agree with its IANA zone."""
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{field} must include an explicit UTC offset.")
        local = value.astimezone(ZoneInfo(timezone_name))
        if (
            local.replace(tzinfo=None) != value.replace(tzinfo=None)
            or local.utcoffset() != value.utcoffset()
        ):
            raise ValueError(f"{field} offset does not match timezone_name.")

    @staticmethod
    def _validate_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
        """Validate one strict decision and normalize any replacement slot."""
        common = {
            "schema_version",
            "event_id",
            "state_version",
            "decision",
            "confirm",
        }
        if set(payload) - (common | {"start_at", "end_at", "timezone_name"}):
            raise ValueError("request body contains unknown fields.")
        if type(payload.get("schema_version")) is not int or payload["schema_version"] != 1:
            raise ValueError("schema_version must equal 1.")
        raw_event_id = payload.get("event_id")
        if not isinstance(raw_event_id, str):
            raise ValueError("event_id must be text.")
        event_id = validate_schedule_identifier(raw_event_id, "event_id")
        if event_id != raw_event_id:
            raise ValueError("event_id must be canonical.")
        state_version = payload.get("state_version")
        if (
            type(state_version) is not int
            or not 1 <= state_version <= _MAX_SQLITE_STATE_VERSION
        ):
            raise ValueError("state_version must be a positive SQLite integer.")
        decision = payload.get("decision")
        if decision not in {"accept", "decline", "reschedule"}:
            raise ValueError("decision is unsupported.")
        if payload.get("confirm") is not True:
            raise ValueError("explicit candidate confirmation is required.")

        result: dict[str, Any] = {
            "event_id": event_id,
            "state_version": state_version,
            "decision": decision,
        }
        target_fields = {"start_at", "end_at", "timezone_name"}
        if decision != "reschedule":
            if target_fields & set(payload):
                raise ValueError("target slot is only valid for reschedule.")
            return result
        if not target_fields.issubset(payload):
            raise ValueError("reschedule target is incomplete.")
        raw_start = payload["start_at"]
        raw_end = payload["end_at"]
        raw_timezone = payload["timezone_name"]
        if not isinstance(raw_start, str) or (
            raw_end is not None and not isinstance(raw_end, str)
        ) or not isinstance(raw_timezone, str) or len(raw_timezone) > 100:
            raise ValueError("reschedule target types are invalid.")
        timezone_name = validate_timezone_name(raw_timezone)
        if timezone_name != raw_timezone:
            raise ValueError("timezone_name must be canonical.")
        raw_start_value = datetime.fromisoformat(raw_start)
        raw_end_value = None if raw_end is None else datetime.fromisoformat(raw_end)
        CandidateScheduleActionWSGIApp._validate_timezone_offset(
            raw_start_value, timezone_name, "start_at"
        )
        if raw_end_value is not None:
            CandidateScheduleActionWSGIApp._validate_timezone_offset(
                raw_end_value, timezone_name, "end_at"
            )
        start_at = normalize_aware_datetime(raw_start_value, "start_at")
        end_at = (
            None
            if raw_end_value is None
            else normalize_aware_datetime(raw_end_value, "end_at")
        )
        if end_at is not None and end_at <= start_at:
            raise ValueError("end_at must be later than start_at.")
        result.update(
            {
                "start_at": start_at,
                "end_at": end_at,
                "timezone_name": timezone_name,
            }
        )
        return result

    @staticmethod
    def _operation_id(user_id: str, decision: Mapping[str, Any]) -> str:
        """Derive a stable operation key without accepting one from the candidate."""
        material = {
            "candidate_id": user_id,
            "event_id": decision["event_id"],
            "event_version": decision["state_version"],
            "decision": decision["decision"],
            "start_at": None if decision.get("start_at") is None else decision["start_at"].isoformat(),
            "end_at": None if decision.get("end_at") is None else decision["end_at"].isoformat(),
            "timezone_name": decision.get("timezone_name"),
        }
        encoded = json.dumps(
            material, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        return "candidate-calendar:" + sha256(encoded).hexdigest()

    @staticmethod
    def _respond(
        start_response: Callable[[str, list[tuple[str, str]]], Any],
        status: str,
        payload: Mapping[str, Any],
        extra_headers: Iterable[tuple[str, str]] = (),
    ) -> list[bytes]:
        """Return a bounded sanitized response with no-store headers."""
        body = json.dumps(
            payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
        start_response(
            status,
            [
                ("Content-Type", "application/json; charset=utf-8"),
                ("Content-Length", str(len(body))),
                ("Cache-Control", "no-store"),
                ("Pragma", "no-cache"),
                ("X-Content-Type-Options", "nosniff"),
                *extra_headers,
            ],
        )
        return [body]



class CandidateScheduleRecoveryWSGIApp:
    """Expose owner-scoped pending-action discovery and evidence-only reconciliation."""

    DISCOVERY_PATH = "/v1/candidate/schedule-action"
    RECONCILE_PATH = "/v1/candidate/schedule-action/reconcile"

    def __init__(
        self,
        delegate: Callable[[Mapping[str, Any], Callable[..., Any]], Iterable[bytes]],
        *,
        database_path: str,
        resolve_bearer: Callable[[str], str | None],
        outcome_plan: SandboxCalendarOutcomePlan | None = None,
    ) -> None:
        if not callable(delegate):
            raise TypeError("delegate must be callable.")
        if not isinstance(database_path, str) or not database_path:
            raise ValueError("database_path must be non-empty text.")
        if not callable(resolve_bearer):
            raise TypeError("resolve_bearer must be callable.")
        self._delegate = delegate
        self._database_path = database_path
        self._resolve_bearer = resolve_bearer
        self._outcome_plan = outcome_plan

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO")
        if path not in {self.DISCOVERY_PATH, self.RECONCILE_PATH}:
            return self._delegate(environ, start_response)
        method = environ.get("REQUEST_METHOD")
        expected = "GET" if path == self.DISCOVERY_PATH else "POST"
        if method != expected:
            return CandidateScheduleActionWSGIApp._respond(
                start_response,
                "405 Method Not Allowed",
                {"error": "method_not_allowed"},
                [("Allow", expected)],
            )
        if path == self.DISCOVERY_PATH:
            return self._discover(environ, start_response)
        return self._reconcile(environ, start_response)

    def _authorize(self, environ, start_response):
        authorization = environ.get("HTTP_AUTHORIZATION", "")
        scheme, separator, credentials = (
            authorization.partition(" ")
            if isinstance(authorization, str)
            else ("", "", "")
        )
        token = credentials.strip() if separator and scheme.casefold() == "bearer" else ""
        try:
            user_id = self._resolve_bearer(token) if token else None
        except Exception:
            return None, CandidateScheduleActionWSGIApp._respond(
                start_response, "500 Internal Server Error", {"error": "internal_error"}
            )
        if not isinstance(user_id, str) or not user_id:
            return None, CandidateScheduleActionWSGIApp._respond(
                start_response,
                "401 Unauthorized",
                {"error": "unauthorized"},
                [("WWW-Authenticate", "Bearer")],
            )
        try:
            canonical = validate_schedule_identifier(user_id, "user_id")
            if canonical != user_id:
                raise ValueError("user identity is not canonical.")
        except (TypeError, ValueError):
            return None, CandidateScheduleActionWSGIApp._respond(
                start_response,
                "401 Unauthorized",
                {"error": "unauthorized"},
                [("WWW-Authenticate", "Bearer")],
            )
        return user_id, None

    def _discover(self, environ, start_response):
        user_id, auth_response = self._authorize(environ, start_response)
        if auth_response is not None:
            return auth_response
        query = environ.get("QUERY_STRING", "")
        try:
            if (
                not isinstance(query, str)
                or len(query) > 2500
                or re.search(r"%(?![0-9A-Fa-f]{2})", query)
            ):
                raise ValueError("invalid query")
            pairs = parse_qsl(
                query,
                keep_blank_values=True,
                strict_parsing=True,
                max_num_fields=1,
                errors="strict",
            )
            if len(pairs) != 1 or pairs[0][0] != "event_id":
                raise ValueError("event_id is required")
            event_id = pairs[0][1]
            if validate_schedule_identifier(event_id, "event_id") != event_id:
                raise ValueError("event_id is not canonical")
        except (TypeError, ValueError, UnicodeDecodeError):
            return CandidateScheduleActionWSGIApp._respond(
                start_response, "400 Bad Request", {"error": "invalid_request"}
            )
        try:
            projection = SQLiteCandidateSchedule(self._database_path).get_pending_action(
                event_id, user_id=user_id
            )
            return CandidateScheduleActionWSGIApp._respond(
                start_response, "200 OK", projection
            )
        except KeyError:
            return CandidateScheduleActionWSGIApp._respond(
                start_response, "404 Not Found", {"error": "not_found"}
            )
        except (TypeError, ValueError):
            return CandidateScheduleActionWSGIApp._respond(
                start_response, "409 Conflict", {"error": "schedule_action_unavailable"}
            )
        except Exception:
            return CandidateScheduleActionWSGIApp._respond(
                start_response, "500 Internal Server Error", {"error": "internal_error"}
            )

    def _reconcile(self, environ, start_response):
        if environ.get("QUERY_STRING", "") != "":
            return CandidateScheduleActionWSGIApp._respond(
                start_response, "400 Bad Request", {"error": "invalid_request"}
            )
        user_id, auth_response = self._authorize(environ, start_response)
        if auth_response is not None:
            return auth_response
        media_type = str(environ.get("CONTENT_TYPE", "")).partition(";")[0]
        if media_type.strip().casefold() != "application/json":
            return CandidateScheduleActionWSGIApp._respond(
                start_response, "415 Unsupported Media Type",
                {"error": "unsupported_media_type"},
            )
        try:
            payload = CandidateScheduleActionWSGIApp._read_json(environ)
            if "completed" not in payload or type(payload["completed"]) is not bool:
                raise ValueError("completed must be a boolean")
            completed = payload["completed"]
            decision_payload = dict(payload)
            del decision_payload["completed"]
            decision = CandidateScheduleActionWSGIApp._validate_payload(decision_payload)
        except (TypeError, ValueError, UnicodeDecodeError, json.JSONDecodeError):
            return CandidateScheduleActionWSGIApp._respond(
                start_response, "400 Bad Request", {"error": "invalid_request"}
            )

        event_id = decision["event_id"]
        operation_id = CandidateScheduleActionWSGIApp._operation_id(user_id, decision)
        try:
            # Authenticate ownership before opening writable provider storage.
            SQLiteCandidateSchedule(self._database_path).get_snapshot(
                event_id, user_id=user_id
            )
        except KeyError:
            return CandidateScheduleActionWSGIApp._respond(
                start_response, "404 Not Found", {"error": "not_found"}
            )
        except Exception:
            return CandidateScheduleActionWSGIApp._respond(
                start_response, "500 Internal Server Error", {"error": "internal_error"}
            )

        database = None
        try:
            database = SQLiteDatabase(self._database_path)
            repository = SQLiteSchedulingRepository(database)
            event = repository.get(event_id)
            if event is None or event.candidate_id != user_id:
                return CandidateScheduleActionWSGIApp._respond(
                    start_response, "404 Not Found", {"error": "not_found"}
                )
            operations = SQLiteExternalActionOperationRepository(database)
            operation = operations.get(operation_id)
            if operation is None:
                return CandidateScheduleActionWSGIApp._respond(
                    start_response, "404 Not Found", {"error": "not_found"}
                )
            if operation.status == ExternalActionStatus.SUCCEEDED and completed:
                return CandidateScheduleActionWSGIApp._respond(
                    start_response, "200 OK",
                    {"schema_version": 1, "outcome": "completed"},
                )
            if operation.status != ExternalActionStatus.RECONCILIATION_REQUIRED:
                return CandidateScheduleActionWSGIApp._respond(
                    start_response, "409 Conflict",
                    {"error": "schedule_action_conflict"},
                )

            projection = SQLiteCandidateSchedule(self._database_path).get_pending_action(
                event_id, user_id=user_id
            )
            if (
                projection.get("outcome") != "pending"
                or projection.get("action") != decision["decision"]
                or projection.get("source_state_version") != decision["state_version"]
                or projection.get("operation_status") != "reconciliation_required"
                or (not completed and projection.get("state_relation") == "applied")
            ):
                return CandidateScheduleActionWSGIApp._respond(
                    start_response, "409 Conflict",
                    {"error": "schedule_action_conflict"},
                )
            if decision["decision"] == "reschedule":
                target = projection.get("target")
                expected_target = {
                    "start_at": decision["start_at"].isoformat(),
                    "end_at": None if decision["end_at"] is None else decision["end_at"].isoformat(),
                    "timezone_name": decision["timezone_name"],
                }
                if target != expected_target:
                    return CandidateScheduleActionWSGIApp._respond(
                        start_response, "409 Conflict",
                        {"error": "schedule_action_conflict"},
                    )
            elif projection.get("target") is not None:
                return CandidateScheduleActionWSGIApp._respond(
                    start_response, "409 Conflict",
                    {"error": "schedule_action_conflict"},
                )

            provider = SQLiteSandboxCalendarProvider(database, self._outcome_plan)
            service = SchedulingService(
                repository,
                provider,
                ExternalActionService(
                    operations,
                    SchedulingService.action_adapter(provider, repository),
                ),
                require_provider_evidence=True,
            )
            resolved = service.resolve_reconciliation(
                operation_id, completed=completed
            )
            if resolved.status == ExternalActionStatus.SUCCEEDED:
                outcome = "completed"
            elif resolved.status == ExternalActionStatus.PREPARED:
                outcome = "not_completed"
            else:
                return CandidateScheduleActionWSGIApp._respond(
                    start_response, "409 Conflict",
                    {"error": "schedule_action_conflict"},
                )
            return CandidateScheduleActionWSGIApp._respond(
                start_response, "200 OK",
                {"schema_version": 1, "outcome": outcome},
            )
        except (
            CalendarReconciliationEvidenceError,
            OperationConflictError,
            SchedulingOperationConflict,
            SchedulingConflictError,
            ValueError,
        ):
            return CandidateScheduleActionWSGIApp._respond(
                start_response, "409 Conflict",
                {"error": "schedule_action_conflict"},
            )
        except KeyError:
            return CandidateScheduleActionWSGIApp._respond(
                start_response, "404 Not Found", {"error": "not_found"}
            )
        except Exception:
            return CandidateScheduleActionWSGIApp._respond(
                start_response, "500 Internal Server Error", {"error": "internal_error"}
            )
        finally:
            if database is not None:
                database.close()

def candidate_schedule_action_openapi_paths() -> dict[str, Any]:
    """Return the strict OpenAPI path for candidate-approved calendar decisions."""
    request_schema = {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "schema_version",
            "event_id",
            "state_version",
            "decision",
            "confirm",
        ],
        "properties": {
            "schema_version": {"const": 1},
            "event_id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 200,
                "pattern": "^[A-Za-z0-9][A-Za-z0-9._:@+-]*$",
            },
            "state_version": {
                "type": "integer",
                "minimum": 1,
                "maximum": _MAX_SQLITE_STATE_VERSION,
            },
            "decision": {"type": "string", "enum": ["accept", "decline", "reschedule"]},
            "confirm": {"const": True},
            "start_at": {"type": "string", "format": "date-time"},
            "end_at": {"type": ["string", "null"], "format": "date-time"},
            "timezone_name": {"type": "string", "minLength": 1, "maxLength": 100},
        },
        "allOf": [
            {
                "if": {
                    "properties": {"decision": {"const": "reschedule"}},
                    "required": ["decision"],
                },
                "then": {"required": ["start_at", "end_at", "timezone_name"]},
                "else": {
                    "not": {
                        "anyOf": [
                            {"required": ["start_at"]},
                            {"required": ["end_at"]},
                            {"required": ["timezone_name"]},
                        ]
                    }
                },
            }
        ],
    }
    outcome_schema = {
        "type": "object",
        "additionalProperties": False,
        "required": ["schema_version", "outcome"],
        "properties": {
            "schema_version": {"const": 1},
            "outcome": {"type": "string", "enum": ["completed", "reconciliation_required"]},
        },
    }
    paths = {
        CandidateScheduleActionWSGIApp.PATH: {
            "post": {
                "operationId": "submitCandidateCalendarDecision",
                "summary": "Accept, decline, or reschedule one owned calendar event",
                "description": (
                    "Requires explicit candidate confirmation and the exact state_version "
                    "from the owner-scoped event snapshot. The server derives the durable "
                    "operation identity. Only the local SQLite sandbox calendar provider is used."
                ),
                "security": [{"bearerAuth": []}],
                "requestBody": {
                    "required": True,
                    "content": {"application/json": {"schema": request_schema}},
                },
                "responses": {
                    "200": {
                        "description": "Calendar decision completed",
                        "headers": {"Cache-Control": {"schema": {"const": "no-store"}}},
                        "content": {"application/json": {"schema": outcome_schema}},
                    },
                    "202": {
                        "description": "Provider outcome is ambiguous; do not retry blindly",
                        "headers": {"Cache-Control": {"schema": {"const": "no-store"}}},
                        "content": {"application/json": {"schema": outcome_schema}},
                    },
                    "400": {"description": "Malformed request", "content": {"application/json": {"schema": _ERROR_SCHEMA}}},
                    "401": {"description": "Candidate authentication failed", "content": {"application/json": {"schema": _ERROR_SCHEMA}}},
                    "404": {"description": "Missing or foreign event", "content": {"application/json": {"schema": _ERROR_SCHEMA}}},
                    "405": {"description": "Only POST is allowed", "headers": {"Allow": {"schema": {"const": "POST"}}}, "content": {"application/json": {"schema": _ERROR_SCHEMA}}},
                    "409": {"description": "Candidate snapshot is stale or the decision conflicts", "content": {"application/json": {"schema": {"type": "object", "required": ["error"], "properties": {"error": {"const": "approval_conflict"}}, "additionalProperties": False}}}},
                    "415": {"description": "Request body is not application/json", "content": {"application/json": {"schema": _ERROR_SCHEMA}}},
                    "500": {"description": "Internal failure", "content": {"application/json": {"schema": _ERROR_SCHEMA}}},
                    "502": {"description": "Sandbox provider reported a definite no-effect failure", "content": {"application/json": {"schema": {"type": "object", "required": ["error"], "properties": {"error": {"const": "calendar_action_failed"}}, "additionalProperties": False}}}},
                },
            }
        }
    }

    pending_schema = {
        "oneOf": [
            {
                "type": "object",
                "required": ["schema_version", "outcome"],
                "properties": {"schema_version": {"const": 1}, "outcome": {"const": "none"}},
                "additionalProperties": False,
            },
            {
                "type": "object",
                "required": [
                    "schema_version", "outcome", "event_id", "action", "operation_status",
                    "source_state_version", "current_state_version", "event_status",
                    "state_relation", "target",
                ],
                "properties": {
                    "schema_version": {"const": 1},
                    "outcome": {"const": "pending"},
                    "event_id": {"type": "string", "maxLength": 200},
                    "action": {"type": "string", "enum": ["accept", "decline", "reschedule"]},
                    "operation_status": {"type": "string", "enum": ["prepared", "in_progress", "reconciliation_required"]},
                    "source_state_version": {"type": "integer", "minimum": 1, "maximum": _MAX_SQLITE_STATE_VERSION},
                    "current_state_version": {"type": "integer", "minimum": 1, "maximum": _MAX_SQLITE_STATE_VERSION},
                    "event_status": {"type": "string", "enum": ["proposed", "accepted", "declined", "reschedule_requested", "cancelled"]},
                    "state_relation": {"type": "string", "enum": ["source", "applied"]},
                    "target": {
                        "oneOf": [
                            {"type": "null"},
                            {
                                "type": "object",
                                "required": ["start_at", "end_at", "timezone_name"],
                                "properties": {
                                    "start_at": {"type": "string", "format": "date-time"},
                                    "end_at": {"type": ["string", "null"], "format": "date-time"},
                                    "timezone_name": {"type": "string", "maxLength": 100},
                                },
                                "additionalProperties": False,
                            },
                        ]
                    },
                },
                "additionalProperties": False,
            },
        ]
    }
    reconciliation_request_schema = dict(request_schema)
    reconciliation_request_schema["required"] = [*request_schema["required"], "completed"]
    reconciliation_request_schema["properties"] = {
        **request_schema["properties"], "completed": {"type": "boolean"}
    }
    reconciliation_response_schema = {
        "type": "object",
        "additionalProperties": False,
        "required": ["schema_version", "outcome"],
        "properties": {
            "schema_version": {"const": 1},
            "outcome": {"type": "string", "enum": ["completed", "not_completed"]},
        },
    }
    paths.update({
        CandidateScheduleRecoveryWSGIApp.DISCOVERY_PATH: {
            "get": {
                "operationId": "discoverCandidateCalendarAction",
                "summary": "Discover one pending calendar action for an owned event",
                "security": [{"bearerAuth": []}],
                "parameters": [{
                    "name": "event_id", "in": "query", "required": True,
                    "schema": {"type": "string", "minLength": 1, "maxLength": 200},
                }],
                "responses": {
                    "200": {"description": "Allowlisted pending action projection", "headers": {"Cache-Control": {"schema": {"const": "no-store"}}}, "content": {"application/json": {"schema": pending_schema}}},
                    "400": {"description": "Malformed query", "content": {"application/json": {"schema": _ERROR_SCHEMA}}},
                    "401": {"description": "Candidate authentication failed", "content": {"application/json": {"schema": _ERROR_SCHEMA}}},
                    "404": {"description": "Missing or foreign event", "content": {"application/json": {"schema": _ERROR_SCHEMA}}},
                    "405": {"description": "Only GET is allowed", "headers": {"Allow": {"schema": {"const": "GET"}}}, "content": {"application/json": {"schema": _ERROR_SCHEMA}}},
                    "409": {"description": "Persisted action state is inconsistent", "content": {"application/json": {"schema": _ERROR_SCHEMA}}},
                },
            }
        },
        CandidateScheduleRecoveryWSGIApp.RECONCILE_PATH: {
            "post": {
                "operationId": "reconcileCandidateCalendarAction",
                "summary": "Reconcile a candidate-approved calendar action from sandbox provider evidence",
                "description": "Requires the original event version and action intent plus explicit candidate attestation. The server verifies PRESENT or ABSENT evidence from the local SQLite sandbox provider; the request never supplies a provider event ID and never executes a provider action.",
                "security": [{"bearerAuth": []}],
                "requestBody": {"required": True, "content": {"application/json": {"schema": reconciliation_request_schema}}},
                "responses": {
                    "200": {"description": "Provider evidence reconciled", "headers": {"Cache-Control": {"schema": {"const": "no-store"}}}, "content": {"application/json": {"schema": reconciliation_response_schema}}},
                    "400": {"description": "Malformed request", "content": {"application/json": {"schema": _ERROR_SCHEMA}}},
                    "401": {"description": "Candidate authentication failed", "content": {"application/json": {"schema": _ERROR_SCHEMA}}},
                    "404": {"description": "Missing or foreign operation", "content": {"application/json": {"schema": _ERROR_SCHEMA}}},
                    "405": {"description": "Only POST is allowed", "headers": {"Allow": {"schema": {"const": "POST"}}}, "content": {"application/json": {"schema": _ERROR_SCHEMA}}},
                    "409": {"description": "Provider evidence is inconclusive or action state conflicts", "content": {"application/json": {"schema": _ERROR_SCHEMA}}},
                    "415": {"description": "Request body is not application/json", "content": {"application/json": {"schema": _ERROR_SCHEMA}}},
                },
            }
        },
    })
    return paths
