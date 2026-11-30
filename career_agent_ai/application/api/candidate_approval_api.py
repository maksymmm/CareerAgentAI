"""Authenticated candidate approval API with a dependency-free WSGI adapter."""

from __future__ import annotations

import json
import math
import re
from urllib.parse import parse_qsl
from hashlib import sha256, sha512
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Iterable, Mapping, Protocol

from career_agent_ai.application.career.approval_contract import MAX_SQLITE_STATE_VERSION
from career_agent_ai.application.career import (
    CandidateApprovalConflictError,
    CandidateApprovalSubmission,
    CandidateApprovalUnavailableError,
    CareerLoopRequest,
    CareerLoopConflictError,
    HumanActionRequiredError,
)
from career_agent_ai.application.career.autonomous_loop_models import (
    CareerLoopResult,
    CareerLoopPhase,
    validate_loop_identifier,
)
from .candidate_sandbox_ui import candidate_sandbox_html
from career_agent_ai.application.scheduling.models import ScheduleStatus, validate_schedule_identifier
from career_agent_ai.application.scheduling.calendar_adapter import CalendarReconciliationEvidenceError
from career_agent_ai.application.scheduling.scheduling_repository import SchedulingOperationConflict
from career_agent_ai.application.jobs.job_application_status import JobApplicationStatus


_STRICT_START_TEXT_PATTERN = (
    r"^(?![\u0009-\u000D\u001C-\u0020\u0085\u00A0\u1680"
    r"\u2000-\u200A\u2028\u2029\u202F\u205F\u3000\uFEFF])"
    r"(?![\s\S]*[\u0009-\u000D\u001C-\u0020\u0085\u00A0\u1680"
    r"\u2000-\u200A\u2028\u2029\u202F\u205F\u3000\uFEFF]$)"
    r"(?![\s\S]*[\u0000-\u0008\u000B-\u001F\uD800-\uDFFF])"
    r"[\s\S]+$"
)


class CandidateApprovalLoop(Protocol):
    def start(self, request: CareerLoopRequest, *, run_id: str | None = None): ...
    def replay_existing_start(
        self, request: CareerLoopRequest, *, run_id: str, user_id: str
    ): ...
    def get_candidate_approval_prompt(self, run_id: str, *, user_id: str): ...
    def get_candidate_run_status(self, run_id: str, *, user_id: str) -> dict[str, Any]: ...
    def list_run_statuses(self, *, user_id: str, limit: int = 25, after: str | None = None,
                          phase: CareerLoopPhase | None = None) -> dict[str, Any]: ...

    def list_applications(self, *, user_id: str, limit: int = 25,
                          after: str | None = None,
                          status: JobApplicationStatus | None = None) -> dict[str, Any]: ...
    def get_application(self, application_id: str, *, user_id: str) -> dict[str, Any]: ...
    def get_application_history(self, application_id: str, *, user_id: str) -> dict[str, Any]: ...
    def get_schedule_event(self, event_id: str, *, user_id: str) -> dict[str, Any]: ...
    def list_schedule_events(self, *, user_id: str, limit: int = 25, after: str | None = None,
                             status: ScheduleStatus | None = None) -> dict[str, Any]: ...
    def list_schedule_actions(self, *, user_id: str, limit: int = 25,
                              after: str | None = None) -> dict[str, Any]: ...
    def resolve_schedule_action_reconciliation(
        self, event_id: str, *, user_id: str, action_kind: str,
        source_state_version: int, action_fingerprint: str,
    ) -> dict[str, Any]: ...
    def resume_candidate_submission(self, *, user_id: str, submission): ...
    def continue_run(self, run_id: str, *, user_id: str): ...
    def resolve_application_reconciliation(
        self, run_id: str, *, user_id: str, submitted: bool,
        provider_submission_id: str | None = None,
        expected_state_version: int | None = None,
    ): ...
    def resolve_message_reconciliation(
        self, run_id: str, *, user_id: str, delivered: bool,
        expected_state_version: int | None = None,
    ): ...
    def resolve_interview_reconciliation(
        self, run_id: str, *, user_id: str, completed: bool,
        provider_event_id: str | None = None,
        expected_state_version: int | None = None,
    ): ...


def start_owner_scoped_run(
    loop: CandidateApprovalLoop,
    request: CareerLoopRequest,
    *,
    client_run_id: str,
) -> CareerLoopResult:
    """Start or replay a run through the shared owner-scoped ID transition."""
    legacy_ids = (
        client_run_id,
        CandidateApprovalWSGIApp._legacy_owner_scoped_run_id(
            request.user_id, client_run_id
        ),
    )
    for legacy_run_id in legacy_ids:
        try:
            return loop.replay_existing_start(
                request, run_id=legacy_run_id, user_id=request.user_id
            )
        except (KeyError, PermissionError):
            pass
    durable_run_id = CandidateApprovalWSGIApp._owner_scoped_run_id(
        request.user_id, client_run_id
    )
    return loop.start(request, run_id=durable_run_id)


class CandidateApprovalWSGIApp:
    """Authenticate a candidate before reading or changing durable loop state."""

    # Accommodate every schema-valid string even when an astral code point is
    # encoded as two six-byte JSON surrogate escapes, while retaining a hard cap.
    MAX_BODY_BYTES = 180_000

    def __init__(
        self,
        loop: CandidateApprovalLoop,
        *,
        resolve_bearer: Callable[[str], str | None],
    ) -> None:
        if not callable(resolve_bearer):
            raise TypeError("resolve_bearer must be callable.")
        self._loop = loop
        self._resolve_bearer = resolve_bearer

    def __call__(self, environ: Mapping[str, Any], start_response) -> Iterable[bytes]:
        path = str(environ.get("PATH_INFO", ""))
        # Missing or malformed WSGI methods must never become an implicit GET.
        raw_method = environ.get("REQUEST_METHOD")
        method = raw_method if isinstance(raw_method, str) else ""
        if not method or not method.isascii() or not method.isalpha() or not method.isupper():
            return self._respond(
                start_response, "405 Method Not Allowed",
                {"error": "method_not_allowed"},
                [("Allow", "GET, POST")],
            )
        if path == "/sandbox/candidate":
            if method != "GET":
                return self._respond(
                    start_response,
                    "405 Method Not Allowed",
                    {"error": "method_not_allowed"},
                    [("Allow", "GET")],
                )
            return self._respond_html(start_response, candidate_sandbox_html())
        parts = path.strip("/").split("/")
        is_start = parts == ["v1", "candidate", "runs"]
        is_applications = parts == ["v1", "candidate", "applications"]
        is_history = parts == ["v1", "candidate", "application", "history"]
        is_application = parts == ["v1", "candidate", "application"] or is_history
        is_schedule = parts == ["v1", "candidate", "schedule-event"]
        is_schedule_list = parts == ["v1", "candidate", "schedule-events"]
        is_schedule_actions = parts == ["v1", "candidate", "schedule-actions"]
        is_schedule_action_reconciliation = parts == [
            "v1", "candidate", "schedule-actions", "reconcile"
        ]
        is_list = (
            parts == ["v1", "candidate", "run-statuses"]
            or is_applications
            or is_schedule_list
            or is_schedule_actions
        )
        is_existing_run = (
            len(parts) == 5
            and parts[:3] == ["v1", "candidate", "runs"]
            and parts[4] in {"approval", "continue", "status", "application-reconciliation",
                             "message-reconciliation", "interview-reconciliation"}
        )
        if (
            not is_start and not is_existing_run and not is_list
            and not is_application and not is_schedule
            and not is_schedule_action_reconciliation
        ):
            return self._respond(start_response, "404 Not Found", {"error": "not_found"})
        authorization = str(environ.get("HTTP_AUTHORIZATION", ""))
        scheme, separator, credentials = authorization.partition(" ")
        token = credentials.strip() if separator and scheme.casefold() == "bearer" else ""
        try:
            user_id = self._resolve_bearer(token) if token else None
        except Exception:
            return self._respond(
                start_response,
                "500 Internal Server Error",
                {"error": "internal_error"},
            )
        if not user_id:
            return self._respond(
                start_response,
                "401 Unauthorized",
                {"error": "unauthorized"},
                [("WWW-Authenticate", "Bearer")],
            )
        if is_existing_run:
            try:
                run_id = validate_loop_identifier(parts[3], "run_id", maximum=200)
            except (TypeError, ValueError) as exc:
                return self._respond(
                    start_response,
                    "400 Bad Request",
                    {"error": "invalid_request", "message": str(exc)[:500]},
                )
        try:
            if is_application or is_schedule:
                if method != "GET":
                    return self._respond(start_response, "405 Method Not Allowed", {"error": "method_not_allowed"}, [("Allow", "GET")])
                try:
                    query = str(environ.get("QUERY_STRING", ""))
                    if len(query) > 2500 or re.search(r"%(?![0-9A-Fa-f]{2})", query):
                        raise ValueError("query too long")
                    pairs = parse_qsl(query, keep_blank_values=True, strict_parsing=True, max_num_fields=1, errors="strict")
                    parameter = "event_id" if is_schedule else "application_id"
                    if len(pairs) != 1 or pairs[0][0] != parameter:
                        raise ValueError("identity is required")
                    identifier = pairs[0][1]
                    if not identifier or len(identifier) > 200 or identifier != identifier.strip():
                        raise ValueError("invalid application_id")
                    identifier.encode("utf-8", errors="strict")
                    if is_schedule and validate_schedule_identifier(identifier, "event_id") != identifier:
                        raise ValueError("invalid event_id")
                except (TypeError, ValueError):
                    return self._respond(start_response, "400 Bad Request", {"error": "invalid_request"})
                if is_schedule:
                    projection = self._loop.get_schedule_event
                else:
                    projection = self._loop.get_application_history if is_history else self._loop.get_application
                return self._respond(start_response, "200 OK", projection(identifier, user_id=user_id))
            if is_list:
                if method != "GET":
                    return self._respond(start_response, "405 Method Not Allowed", {"error": "method_not_allowed"}, [("Allow", "GET")])
                try:
                    query = str(environ.get("QUERY_STRING", ""))
                    # 200 scalars * 4 UTF-8 bytes * 3 escape characters + overhead.
                    if len(query) > (2500 if is_applications else 1000):
                        raise ValueError("query too long")
                    if (is_schedule_list or is_schedule_actions) and re.search(r"%(?![0-9A-Fa-f]{2})", query):
                        raise ValueError("invalid escape")
                    pairs = parse_qsl(query, keep_blank_values=True, strict_parsing=True,
                                      max_num_fields=3,
                                      errors="strict")
                    values = dict(pairs)
                    if is_applications or is_schedule_list:
                        allowed = {"limit", "after", "status"}
                    elif is_schedule_actions:
                        allowed = {"limit", "after"}
                    else:
                        allowed = {"limit", "after", "phase"}
                    if len(values) != len(pairs) or set(values) - allowed:
                        raise ValueError("unknown or duplicate query parameter")
                    raw_limit = values.get("limit", "25")
                    if not raw_limit.isascii() or not raw_limit.isdecimal() or len(raw_limit) > 3:
                        raise ValueError("invalid limit")
                    limit = int(raw_limit)
                    if not 1 <= limit <= 100:
                        raise ValueError("invalid limit")
                    after = values.get("after")
                    if after is not None:
                        if is_applications:
                            if not after or len(after) > 200 or after != after.strip():
                                raise ValueError("invalid cursor")
                            after.encode("utf-8", errors="strict")
                        elif is_schedule_list or is_schedule_actions:
                            if validate_schedule_identifier(after, "after") != after:
                                raise ValueError("invalid cursor")
                        elif validate_loop_identifier(after, "after") != after:
                            raise ValueError("invalid cursor")
                    status = None
                    if is_applications and "status" in values:
                        status = JobApplicationStatus(values["status"])
                    elif is_schedule_list and "status" in values:
                        status = ScheduleStatus(values["status"])
                    phase = None
                    if not is_applications and not is_schedule_list and not is_schedule_actions and "phase" in values:
                        phase = CareerLoopPhase(values["phase"])
                except (TypeError, ValueError):
                    return self._respond(start_response, "400 Bad Request", {"error": "invalid_request"})
                if is_schedule_list:
                    collection = self._loop.list_schedule_events
                elif is_schedule_actions:
                    collection = self._loop.list_schedule_actions
                else:
                    collection = self._loop.list_applications if is_applications else self._loop.list_run_statuses
                arguments = {"user_id": user_id, "limit": limit, "after": after}
                if is_applications or (is_schedule_list and status is not None):
                    arguments["status"] = status
                elif not is_schedule_list and not is_schedule_actions and phase is not None:
                    arguments["phase"] = phase
                return self._respond(start_response, "200 OK", collection(**arguments))
            if is_schedule_action_reconciliation:
                if method != "POST":
                    return self._respond(
                        start_response, "405 Method Not Allowed",
                        {"error": "method_not_allowed"}, [("Allow", "POST")],
                    )
                media_type = str(environ.get("CONTENT_TYPE", "")).partition(";")[0]
                if media_type.strip().casefold() != "application/json":
                    return self._respond(
                        start_response, "415 Unsupported Media Type",
                        {"error": "unsupported_media_type"},
                    )
                try:
                    payload = self._read_json(environ)
                    (
                        event_id, action_kind, source_state_version,
                        action_fingerprint,
                    ) = self._schedule_action_reconciliation(payload)
                except (TypeError, ValueError, InvalidOperation) as exc:
                    return self._respond(
                        start_response, "400 Bad Request",
                        {"error": "invalid_request", "message": str(exc)[:500]},
                    )
                try:
                    result = self._loop.resolve_schedule_action_reconciliation(
                        event_id,
                        user_id=user_id,
                        action_kind=action_kind,
                        source_state_version=source_state_version,
                        action_fingerprint=action_fingerprint,
                    )
                except CalendarReconciliationEvidenceError:
                    return self._respond(
                        start_response, "409 Conflict",
                        {"error": "reconciliation_evidence_unavailable"},
                    )
                except SchedulingOperationConflict:
                    return self._respond(
                        start_response, "409 Conflict",
                        {"error": "schedule_action_conflict"},
                    )
                return self._respond(start_response, "200 OK", result)
            if is_start:
                if method != "POST":
                    return self._respond(
                        start_response,
                        "405 Method Not Allowed",
                        {"error": "method_not_allowed"},
                        [("Allow", "POST")],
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
                    request, _ = self._start_request(payload, user_id=user_id)
                except (TypeError, ValueError, InvalidOperation) as exc:
                    return self._respond(
                        start_response,
                        "400 Bad Request",
                        {"error": "invalid_request", "message": str(exc)[:500]},
                    )
                try:
                    result = start_owner_scoped_run(
                        self._loop, request, client_run_id=payload["run_id"]
                    )
                except CareerLoopConflictError:
                    return self._respond(
                        start_response,
                        "409 Conflict",
                        {"error": "run_conflict"},
                    )
                return self._respond(
                    start_response,
                    "201 Created",
                    {"run_id": result.run_id, "phase": result.phase.value},
                )
            if parts[4] == "status":
                if method != "GET":
                    return self._respond(
                        start_response, "405 Method Not Allowed",
                        {"error": "method_not_allowed"}, [("Allow", "GET")],
                    )
                return self._respond(
                    start_response, "200 OK",
                    self._loop.get_candidate_run_status(run_id, user_id=user_id),
                )
            if parts[4] == "continue":
                if method != "POST":
                    return self._respond(
                        start_response,
                        "405 Method Not Allowed",
                        {"error": "method_not_allowed"},
                        [("Allow", "POST")],
                    )
                try:
                    result = self._loop.continue_run(run_id, user_id=user_id)
                except HumanActionRequiredError:
                    return self._respond(
                        start_response,
                        "409 Conflict",
                        {"error": "recovery_unavailable"},
                    )
                return self._respond(
                    start_response,
                    "200 OK",
                    {"run_id": result.run_id, "phase": result.phase.value},
                )
            if parts[4] == "application-reconciliation":
                if method != "POST":
                    return self._respond(
                        start_response, "405 Method Not Allowed",
                        {"error": "method_not_allowed"}, [("Allow", "POST")],
                    )
                media_type = str(environ.get("CONTENT_TYPE", "")).partition(";")[0]
                if media_type.strip().casefold() != "application/json":
                    return self._respond(
                        start_response, "415 Unsupported Media Type",
                        {"error": "unsupported_media_type"},
                    )
                try:
                    payload = self._read_json(environ)
                    (submitted, provider_submission_id,
                     expected_state_version) = self._application_reconciliation(payload)
                except (TypeError, ValueError, InvalidOperation) as exc:
                    return self._respond(
                        start_response, "400 Bad Request",
                        {"error": "invalid_request", "message": str(exc)[:500]},
                    )
                result = self._loop.resolve_application_reconciliation(
                    run_id, user_id=user_id, submitted=submitted,
                    provider_submission_id=provider_submission_id,
                    expected_state_version=expected_state_version,
                )
                return self._respond(
                    start_response, "200 OK",
                    {"run_id": result.run_id, "phase": result.phase.value},
                )
            if parts[4] == "message-reconciliation":
                if method != "POST":
                    return self._respond(
                        start_response, "405 Method Not Allowed",
                        {"error": "method_not_allowed"}, [("Allow", "POST")],
                    )
                media_type = str(environ.get("CONTENT_TYPE", "")).partition(";")[0]
                if media_type.strip().casefold() != "application/json":
                    return self._respond(
                        start_response, "415 Unsupported Media Type",
                        {"error": "unsupported_media_type"},
                    )
                try:
                    payload = self._read_json(environ)
                    delivered, expected_state_version = self._message_reconciliation(payload)
                except (TypeError, ValueError, InvalidOperation) as exc:
                    return self._respond(
                        start_response, "400 Bad Request",
                        {"error": "invalid_request", "message": str(exc)[:500]},
                    )
                result = self._loop.resolve_message_reconciliation(
                    run_id, user_id=user_id, delivered=delivered,
                    expected_state_version=expected_state_version,
                )
                return self._respond(
                    start_response, "200 OK",
                    {"run_id": result.run_id, "phase": result.phase.value},
                )
            if parts[4] == "interview-reconciliation":
                if method != "POST":
                    return self._respond(
                        start_response, "405 Method Not Allowed",
                        {"error": "method_not_allowed"}, [("Allow", "POST")],
                    )
                media_type = str(environ.get("CONTENT_TYPE", "")).partition(";")[0]
                if media_type.strip().casefold() != "application/json":
                    return self._respond(
                        start_response, "415 Unsupported Media Type",
                        {"error": "unsupported_media_type"},
                    )
                try:
                    payload = self._read_json(environ)
                    (completed, provider_event_id,
                     expected_state_version) = self._interview_reconciliation(payload)
                except (TypeError, ValueError, InvalidOperation) as exc:
                    return self._respond(
                        start_response, "400 Bad Request",
                        {"error": "invalid_request", "message": str(exc)[:500]},
                    )
                result = self._loop.resolve_interview_reconciliation(
                    run_id, user_id=user_id, completed=completed,
                    provider_event_id=provider_event_id,
                    expected_state_version=expected_state_version,
                )
                return self._respond(
                    start_response, "200 OK",
                    {"run_id": result.run_id, "phase": result.phase.value},
                )
            if method == "GET":
                return self._respond(
                    start_response,
                    "200 OK",
                    self._loop.get_candidate_approval_prompt(run_id, user_id=user_id).to_dict(),
                )
            if method == "POST":
                media_type = str(environ.get("CONTENT_TYPE", "")).partition(";")[0]
                if media_type.strip().casefold() != "application/json":
                    return self._respond(
                        start_response,
                        "415 Unsupported Media Type",
                        {"error": "unsupported_media_type"},
                    )
                try:
                    payload = self._read_json(environ)
                    submission = CandidateApprovalSubmission.from_mapping(payload)
                    if submission.run_id != run_id:
                        raise ValueError(
                            "approval payload run_id does not match the URL."
                        )
                except (TypeError, ValueError, InvalidOperation) as exc:
                    return self._respond(
                        start_response,
                        "400 Bad Request",
                        {"error": "invalid_request", "message": str(exc)[:500]},
                    )
                result = self._loop.resume_candidate_submission(
                    user_id=user_id, submission=submission
                )
                return self._respond(
                    start_response,
                    "200 OK",
                    {"run_id": result.run_id, "phase": result.phase.value},
                )
            return self._respond(
                start_response,
                "405 Method Not Allowed",
                {"error": "method_not_allowed"},
                [("Allow", "GET, POST")],
            )
        except (KeyError, PermissionError):
            return self._respond(start_response, "404 Not Found", {"error": "not_found"})
        except CalendarReconciliationEvidenceError:
            return self._respond(
                start_response, "409 Conflict",
                {"error": "reconciliation_evidence_unavailable"},
            )
        except SchedulingOperationConflict:
            return self._respond(
                start_response, "409 Conflict",
                {"error": "schedule_action_conflict"},
            )
        except (CandidateApprovalConflictError, CareerLoopConflictError):
            return self._respond(
                start_response,
                "409 Conflict",
                {"error": "approval_conflict"},
            )
        except CandidateApprovalUnavailableError:
            return self._respond(
                start_response,
                "409 Conflict",
                {"error": "approval_unavailable"},
            )
        except Exception:
            return self._respond(
                start_response,
                "500 Internal Server Error",
                {"error": "internal_error"},
            )

    @staticmethod
    def _start_request(
        payload: Mapping[str, Any], *, user_id: str
    ) -> tuple[CareerLoopRequest, str]:
        """Build a sandbox run request bound to the authenticated candidate."""
        allowed = {"schema_version", "run_id", "keyword", "candidate_profile", "location"}
        required = {"schema_version", "run_id", "keyword", "candidate_profile"}
        unknown = set(payload) - allowed
        missing = required - set(payload)
        if unknown:
            raise ValueError("start body contains unknown fields.")
        if missing:
            raise ValueError("start body is missing required fields.")
        schema_version = payload["schema_version"]
        if type(schema_version) not in {int, float, Decimal} or schema_version != 1:
            raise ValueError("schema_version must equal 1.")
        raw_run_id = payload["run_id"]
        run_id = validate_loop_identifier(raw_run_id, "run_id", maximum=120)
        if run_id != raw_run_id:
            raise ValueError("run_id must match the published identifier pattern.")
        keyword = CandidateApprovalWSGIApp._strict_start_text(
            payload["keyword"], "keyword", maximum=500
        )
        candidate_profile = CandidateApprovalWSGIApp._strict_start_text(
            payload["candidate_profile"], "candidate_profile", maximum=12_000
        )
        location = CandidateApprovalWSGIApp._strict_start_text(
            payload.get("location", ""), "location", maximum=500, allow_empty=True
        )
        request = CareerLoopRequest(
            user_id=user_id,
            keyword=keyword,
            candidate_profile=candidate_profile,
            location=location,
        )
        return request, CandidateApprovalWSGIApp._owner_scoped_run_id(
            request.user_id, run_id
        )

    @staticmethod
    def _reconciliation_state_version(value: Any) -> int:
        """Validate a state version before converting untrusted numeric values."""
        error = "state_version must be a non-negative SQLite integer."
        if type(value) is int:
            if 0 <= value <= MAX_SQLITE_STATE_VERSION:
                return value
            raise ValueError(error)
        if type(value) is float:
            if (
                not math.isfinite(value)
                or not value.is_integer()
                or value < 0
                or value > MAX_SQLITE_STATE_VERSION
            ):
                raise ValueError(error)
            return int(value)
        if type(value) is Decimal:
            if (
                not value.is_finite()
                or value < 0
                or value > MAX_SQLITE_STATE_VERSION
                or value != value.to_integral_value()
            ):
                raise ValueError(error)
            return int(value)
        raise ValueError(error)

    @staticmethod
    def _application_reconciliation(
        payload: Mapping[str, Any],
    ) -> tuple[bool, str | None, int]:
        """Validate one independently observed application provider outcome."""
        allowed = {
            "schema_version", "state_version", "submitted", "provider_submission_id"
        }
        required = {"schema_version", "state_version", "submitted"}
        if set(payload) - allowed or not required <= set(payload):
            raise ValueError("reconciliation body has unknown or missing fields.")
        if (
            type(payload["schema_version"]) not in {int, float, Decimal}
            or payload["schema_version"] != 1
        ):
            raise ValueError("schema_version must equal 1.")
        normalized_state_version = CandidateApprovalWSGIApp._reconciliation_state_version(
            payload["state_version"]
        )
        submitted = payload["submitted"]
        if type(submitted) is not bool:
            raise ValueError("submitted must be a boolean.")
        if submitted:
            provider_submission_id = payload.get("provider_submission_id")
            if not isinstance(provider_submission_id, str):
                raise ValueError("provider_submission_id must be text.")
            if (
                not provider_submission_id
                or len(provider_submission_id) > 1_000
                or provider_submission_id != provider_submission_id.strip()
                or any(ord(ch) < 32 or ord(ch) == 127 for ch in provider_submission_id)
                or any(0xD800 <= ord(ch) <= 0xDFFF for ch in provider_submission_id)
            ):
                raise ValueError("provider_submission_id is malformed.")
        elif "provider_submission_id" in payload:
            raise ValueError("provider_submission_id is forbidden when submitted is false.")
        else:
            provider_submission_id = None
        return submitted, provider_submission_id, normalized_state_version

    @staticmethod
    def _message_reconciliation(payload: Mapping[str, Any]) -> tuple[bool, int]:
        """Validate one independently observed message provider outcome."""
        if set(payload) != {"schema_version", "state_version", "delivered"}:
            raise ValueError("message reconciliation body has unknown or missing fields.")
        if (
            type(payload["schema_version"]) not in {int, float, Decimal}
            or payload["schema_version"] != 1
        ):
            raise ValueError("schema_version must equal 1.")
        normalized_state_version = CandidateApprovalWSGIApp._reconciliation_state_version(
            payload["state_version"]
        )
        delivered = payload["delivered"]
        if type(delivered) is not bool:
            raise ValueError("delivered must be a boolean.")
        return delivered, normalized_state_version

    @staticmethod
    def _interview_reconciliation(
        payload: Mapping[str, Any],
    ) -> tuple[bool, str | None, int]:
        """Validate one independently observed calendar provider outcome."""
        allowed = {"schema_version", "state_version", "completed", "provider_event_id"}
        if not set(payload).issubset(allowed) or not {
            "schema_version", "state_version", "completed"
        }.issubset(payload):
            raise ValueError("interview reconciliation body has unknown or missing fields.")
        if (
            type(payload["schema_version"]) not in {int, float, Decimal}
            or payload["schema_version"] != 1
        ):
            raise ValueError("schema_version must equal 1.")
        normalized_state_version = CandidateApprovalWSGIApp._reconciliation_state_version(
            payload["state_version"]
        )
        completed = payload["completed"]
        if type(completed) is not bool:
            raise ValueError("completed must be a boolean.")
        if completed:
            provider_event_id = payload.get("provider_event_id")
            if (
                not isinstance(provider_event_id, str)
                or not provider_event_id
                or len(provider_event_id) > 1_000
                or provider_event_id != provider_event_id.strip()
                or any(ord(ch) < 32 or ord(ch) == 127 for ch in provider_event_id)
                or any(0xD800 <= ord(ch) <= 0xDFFF for ch in provider_event_id)
            ):
                raise ValueError("provider_event_id is malformed.")
        elif "provider_event_id" in payload:
            raise ValueError("provider_event_id is forbidden when completed is false.")
        else:
            provider_event_id = None
        return completed, provider_event_id, normalized_state_version

    @staticmethod
    def _schedule_action_reconciliation(
        payload: Mapping[str, Any],
    ) -> tuple[str, str, int, str]:
        """Validate one positive, version-bound calendar-action evidence attestation."""
        allowed = {
            "schema_version", "event_id", "action_kind", "source_state_version",
            "action_fingerprint", "confirm_completed",
        }
        if set(payload) != allowed:
            raise ValueError("schedule action reconciliation body has unknown or missing fields.")
        if (
            type(payload["schema_version"]) not in {int, float, Decimal}
            or payload["schema_version"] != 1
        ):
            raise ValueError("schema_version must equal 1.")
        raw_event_id = payload["event_id"]
        event_id = validate_schedule_identifier(raw_event_id, "event_id")
        if event_id != raw_event_id:
            raise ValueError("event_id must be canonical.")
        action_kind = payload["action_kind"]
        if not isinstance(action_kind, str) or action_kind not in {"accept", "decline", "reschedule"}:
            raise ValueError("Unsupported candidate calendar action kind.")
        source_state_version = CandidateApprovalWSGIApp._reconciliation_state_version(
            payload["source_state_version"]
        )
        if source_state_version < 1:
            raise ValueError("source_state_version must be positive.")
        action_fingerprint = payload["action_fingerprint"]
        if (
            not isinstance(action_fingerprint, str)
            or re.fullmatch(r"[0-9a-f]{64}", action_fingerprint) is None
        ):
            raise ValueError("action_fingerprint must be a lowercase SHA-256 digest.")
        if payload["confirm_completed"] is not True:
            raise ValueError("confirm_completed must be true.")
        return event_id, action_kind, source_state_version, action_fingerprint

    @staticmethod
    def _owner_scoped_run_id(user_id: str, client_run_id: str) -> str:
        """Derive a generation-namespaced key outside the legacy input space."""
        material = f"{len(user_id)}:{user_id}{len(client_run_id)}:{client_run_id}"
        return f"scoped-v2:{sha512(material.encode('utf-8')).hexdigest()}"

    @staticmethod
    def _legacy_owner_scoped_run_id(user_id: str, client_run_id: str) -> str:
        """Derive the transitional SHA-256 key for compatible replay only."""
        material = f"{len(user_id)}:{user_id}{len(client_run_id)}:{client_run_id}"
        return sha256(material.encode("utf-8")).hexdigest()

    @staticmethod
    def _strict_start_text(
        value: Any, field: str, *, maximum: int, allow_empty: bool = False
    ) -> str:
        """Validate raw text exactly as published, without hidden normalization."""
        if not isinstance(value, str) or len(value) > maximum:
            raise ValueError(f"{field} must not exceed {maximum} characters.")
        if value == "" and allow_empty:
            return value
        if not value or value[0].isspace() or value[-1].isspace() or "\ufeff" in {
            value[0], value[-1]
        }:
            raise ValueError(f"{field} must be non-empty without outer whitespace.")
        if any(ord(ch) < 32 and ch not in "\n\t" for ch in value):
            raise ValueError(f"{field} contains forbidden control characters.")
        if any(0xD800 <= ord(ch) <= 0xDFFF for ch in value):
            raise ValueError(f"{field} contains a forbidden Unicode surrogate.")
        return value

    def _read_json(self, environ: Mapping[str, Any]) -> Mapping[str, Any]:
        try:
            length = int(str(environ.get("CONTENT_LENGTH", "0")))
        except ValueError as exc:
            raise ValueError("Content-Length must be an integer.") from exc
        if length < 1 or length > self.MAX_BODY_BYTES:
            raise ValueError("approval body size is invalid.")
        body = environ["wsgi.input"].read(length)
        if len(body) != length:
            raise ValueError("approval body is incomplete.")
        try:
            payload = json.loads(
                body.decode("utf-8"),
                object_pairs_hook=self._unique_json_object,
                parse_float=Decimal,
            )
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("approval body must be valid UTF-8 JSON.") from exc
        if not isinstance(payload, Mapping):
            raise ValueError("approval body must be a JSON object.")
        return payload

    @staticmethod
    def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        """Reject ambiguous JSON members, including escaped equivalent names."""
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("approval body contains duplicate JSON members.")
            result[key] = value
        return result

    @staticmethod
    def _respond(start_response, status: str, payload: Mapping[str, Any], extra=None):
        body = json.dumps(dict(payload), sort_keys=True, separators=(",", ":")).encode()
        headers = [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"),
        ]
        headers.extend(extra or [])
        start_response(status, headers)
        return (body,)

    @staticmethod
    def _respond_html(start_response, body: bytes):
        headers = [
            ("Content-Type", "text/html; charset=utf-8"),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"),
            ("Referrer-Policy", "no-referrer"),
            (
                "Content-Security-Policy",
                "default-src 'none'; style-src 'unsafe-inline'; "
                "script-src 'unsafe-inline'; connect-src 'self'; "
                "base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
            ),
        ]
        start_response("200 OK", headers)
        return (body,)


def candidate_approval_openapi_document() -> dict[str, Any]:
    """Return the OpenAPI 3.1 contract for the candidate approval boundary."""
    error_schema = {
        "type": "object",
        "required": ["error"],
        "properties": {"error": {"type": "string"}},
        "additionalProperties": True,
    }
    prompt_schema = {
        "type": "object",
        "required": [
            "schema_version", "run_id", "state_version", "action_kind", "title",
            "details", "action_fingerprint", "allowed_decisions",
        ],
        "properties": {
            "schema_version": {"type": "integer", "const": 1},
            "run_id": {"type": "string", "minLength": 1},
            "state_version": {"type": "integer", "minimum": 0, "maximum": MAX_SQLITE_STATE_VERSION},
            "action_kind": {"type": "string"},
            "title": {"type": "string"},
            "details": {"type": "object", "additionalProperties": True},
            "action_fingerprint": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "allowed_decisions": {
                "type": "array",
                "items": {"type": "string", "enum": ["approve", "decline"]},
                "uniqueItems": True,
            },
        },
        "additionalProperties": False,
    }
    submission_schema = {
        "type": "object",
        "required": [
            "schema_version", "run_id", "state_version", "action_fingerprint", "decision",
        ],
        "properties": {
            "schema_version": {"type": "integer", "const": 1},
            "run_id": {"type": "string", "minLength": 1},
            "state_version": {"type": "integer", "minimum": 0, "maximum": MAX_SQLITE_STATE_VERSION},
            "action_fingerprint": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "decision": {"type": "string", "enum": ["approve", "decline"]},
        },
        "additionalProperties": False,
    }
    reconciliation_schema = {
        "type": "object",
        "required": ["schema_version", "state_version", "submitted"],
        "properties": {
            "schema_version": {"type": "integer", "const": 1},
            "state_version": {"type": "integer", "minimum": 0, "maximum": MAX_SQLITE_STATE_VERSION},
            "submitted": {"type": "boolean"},
            "provider_submission_id": {
                "type": "string", "minLength": 1, "maxLength": 1_000,
                "pattern": (
                    r"^(?![\s\S]*[\u0000-\u001F\u007F\uD800-\uDFFF])"
                    r"\S(?:[\s\S]*\S)?$"
                ),
            },
        },
        "additionalProperties": False,
        "allOf": [{
            "if": {"properties": {"submitted": {"const": True}}},
            "then": {"required": ["provider_submission_id"]},
            "else": {"not": {"required": ["provider_submission_id"]}},
        }],
    }
    message_reconciliation_schema = {
        "type": "object",
        "required": ["schema_version", "state_version", "delivered"],
        "properties": {
            "schema_version": {"type": "integer", "const": 1},
            "state_version": {"type": "integer", "minimum": 0, "maximum": MAX_SQLITE_STATE_VERSION},
            "delivered": {"type": "boolean"},
        },
        "additionalProperties": False,
    }
    interview_reconciliation_schema = {
        "type": "object",
        "required": ["schema_version", "state_version", "completed"],
        "properties": {
            "schema_version": {"type": "integer", "const": 1},
            "state_version": {"type": "integer", "minimum": 0, "maximum": MAX_SQLITE_STATE_VERSION},
            "completed": {"type": "boolean"},
            "provider_event_id": {
                "type": "string", "minLength": 1, "maxLength": 1_000,
                "pattern": r"^(?![\s\S]*[\u0000-\u001F\u007F\uD800-\uDFFF])\S(?:[\s\S]*\S)?$",
            },
        },
        "additionalProperties": False,
        "allOf": [{
            "if": {"properties": {"completed": {"const": True}}},
            "then": {"required": ["provider_event_id"]},
            "else": {"not": {"required": ["provider_event_id"]}},
        }],
    }
    start_schema = {
        "type": "object",
        "required": [
            "schema_version", "run_id", "keyword", "candidate_profile",
        ],
        "properties": {
            "schema_version": {"type": "integer", "const": 1},
            "run_id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 120,
                "pattern": "^[A-Za-z0-9][A-Za-z0-9._:@+-]*$",
            },
            "keyword": {
                "type": "string", "minLength": 1, "maxLength": 500,
                "pattern": _STRICT_START_TEXT_PATTERN,
            },
            "candidate_profile": {
                "type": "string", "minLength": 1, "maxLength": 12_000,
                "pattern": _STRICT_START_TEXT_PATTERN,
            },
            "location": {
                "type": "string", "maxLength": 500,
                "pattern": f"^(?:|{_STRICT_START_TEXT_PATTERN[1:-1]})$",
            },
        },
        "additionalProperties": False,
    }
    recovery_conflict_schema = {
        "oneOf": [
            {
                "type": "object",
                "required": ["error"],
                "properties": {"error": {"const": "recovery_unavailable"}},
                "additionalProperties": False,
            },
            {
                "type": "object",
                "required": ["error"],
                "properties": {"error": {"const": "approval_conflict"}},
                "additionalProperties": False,
            },
        ]
    }
    approval_conflict_schema = {
        "type": "object",
        "required": ["error"],
        "properties": {"error": {"const": "approval_conflict"}},
        "additionalProperties": False,
    }

    def content(schema: Mapping[str, Any]) -> dict[str, Any]:
        return {"application/json": {"schema": schema}}

    health_schema = {
        "type": "object",
        "required": ["status"],
        "properties": {"status": {"const": "ok"}},
        "additionalProperties": False,
    }
    unavailable_schema = {
        "type": "object",
        "required": ["status"],
        "properties": {"status": {"const": "unavailable"}},
        "additionalProperties": False,
    }
    probe_method_response = {"description": "Only GET is allowed"}

    common_responses = {
        "400": {"description": "Malformed approval request", "content": content(error_schema)},
        "401": {"description": "Missing or invalid bearer token", "content": content(error_schema)},
        "404": {
            "description": "Run is missing or not owned by the candidate",
            "content": content(error_schema),
        },
        "500": {
            "description": "Sanitized internal service failure",
            "content": content(error_schema),
        },
    }
    document = {
        "openapi": "3.1.0",
        "info": {"title": "CareerAgentAI Candidate Approval API", "version": "1.0.0"},
        "components": {
            "securitySchemes": {"bearerAuth": {"type": "http", "scheme": "bearer"}}
        },
        "paths": {
            "/healthz": {
                "get": {
                    "operationId": "getCandidateServiceHealth",
                    "security": [],
                    "responses": {
                        "200": {
                            "description": "Candidate service is alive",
                            "content": content(health_schema),
                        },
                        "405": probe_method_response,
                    },
                },
            },
            "/readyz": {
                "get": {
                    "operationId": "getCandidateServiceReadiness",
                    "security": [],
                    "responses": {
                        "200": {
                            "description": "Candidate service storage is ready",
                            "content": content(health_schema),
                        },
                        "503": {
                            "description": "Candidate service storage is unavailable",
                            "content": content(unavailable_schema),
                        },
                        "405": probe_method_response,
                    },
                },
            },
            "/sandbox/candidate": {
                "get": {
                    "operationId": "getCandidateSandbox",
                    "security": [],
                    "responses": {
                        "200": {
                            "description": "Static candidate sandbox interface",
                            "content": {
                                "text/html": {"schema": {"type": "string"}}
                            },
                        },
                        "405": {
                            "description": "Only GET is allowed",
                            "content": content(error_schema),
                        },
                    },
                },
            },
            "/v1/candidate/applications": {
                "get": {
                    "operationId": "listCandidateApplications",
                    "security": [{"bearerAuth": []}],
                    "parameters": [
                        {"name": "limit", "in": "query", "schema": {"type": "integer", "minimum": 1, "maximum": 100, "default": 25}},
                        {"name": "after", "in": "query", "description": "Exclusive application-ID cursor, not an ownership credential", "schema": {"type": "string", "minLength": 1, "maxLength": 200}},
                        {"name": "status", "in": "query", "description": "Optional lifecycle-status filter retained across keyset pages", "schema": {"type": "string", "enum": ["saved", "applied", "interview", "offer", "rejected", "withdrawn"]}},
                    ],
                    "responses": {
                        "200": {"description": "Read-only owner-only application snapshots; unknown/duplicate query parameters rejected",
                            "headers": {"Cache-Control": {"schema": {"const": "no-store"}}},
                            "content": content({"type": "object", "additionalProperties": False,
                                "required": ["schema_version", "items", "next_after"], "properties": {
                                    "schema_version": {"const": 1},
                                    "next_after": {"type": ["string", "null"]},
                                    "items": {"type": "array", "maxItems": 100, "items": {
                                        "type": "object", "additionalProperties": False,
                                        "required": ["application_id", "job_id", "company_id", "job_title", "status", "state_version", "created_at", "updated_at"],
                                        "properties": {
                                            "application_id": {"type": "string", "minLength": 1, "maxLength": 200},
                                            "job_id": {"type": "string", "minLength": 1, "maxLength": 200},
                                            "company_id": {"type": "string", "maxLength": 200},
                                            "job_title": {"type": "string", "maxLength": 500},
                                            "status": {"enum": ["saved", "applied", "interview", "offer", "rejected", "withdrawn"]},
                                            "state_version": {"type": "integer", "minimum": 1},
                                            "created_at": {"type": "string", "format": "date-time"},
                                            "updated_at": {"type": "string", "format": "date-time"},
                                        }}},
                                }})},
                        **common_responses,
                        "405": {"description": "Only GET is allowed", "headers": {"Allow": {"schema": {"const": "GET"}}}, "content": content(error_schema)},
                    },
                },
            },
            "/v1/candidate/run-statuses": {
                "get": {
                    "operationId": "listCandidateRunStatuses",
                    "security": [{"bearerAuth": []}],
                    "parameters": [
                        {"name": "limit", "in": "query", "schema": {"type": "integer", "minimum": 1, "maximum": 100, "default": 25}},
                        {"name": "after", "in": "query", "description": "Exclusive run-ID keyset cursor; never an ownership credential", "schema": {"type": "string", "minLength": 1, "maxLength": 200}},
                        {"name": "phase", "in": "query", "description": "Optional exact lifecycle phase filter retained across keyset pages", "schema": {"type": "string", "enum": [phase.value for phase in CareerLoopPhase]}},
                    ],
                    "responses": {
                        "200": {"description": "Owner-only minimal status page; unknown/duplicate query parameters rejected",
                            "headers": {"Cache-Control": {"schema": {"const": "no-store"}}},
                            "content": content({"type": "object", "additionalProperties": False,
                                "required": ["schema_version", "items", "next_after"], "properties": {
                                    "schema_version": {"const": 1},
                                    "items": {"type": "array", "maxItems": 100, "items": {"$ref": "#/paths/~1v1~1candidate~1runs~1{run_id}~1status/get/responses/200/content/application~1json/schema"}},
                                    "next_after": {"type": ["string", "null"]},
                                }})},
                        **common_responses,
                        "405": {"description": "Only GET is allowed", "headers": {"Allow": {"schema": {"const": "GET"}}}, "content": content(error_schema)},
                    },
                },
            },
            "/v1/candidate/runs": {
                "post": {
                    "operationId": "startCandidateRun",
                    "security": [{"bearerAuth": []}],
                    "requestBody": {
                        "required": True,
                        "content": content(start_schema),
                    },
                    "responses": {
                        "201": {
                            "description": "Sandbox candidate run started",
                            "content": content({
                                "type": "object",
                                "required": ["run_id", "phase"],
                                "properties": {
                                    "run_id": {"type": "string"},
                                    "phase": {"type": "string"},
                                },
                                "additionalProperties": False,
                            }),
                        },
                        **common_responses,
                        "409": {
                            "description": "Run identifier already exists",
                            "content": content({
                                "type": "object",
                                "required": ["error"],
                                "properties": {"error": {"const": "run_conflict"}},
                                "additionalProperties": False,
                            }),
                        },
                        "415": {
                            "description": "Request body is not application/json",
                            "content": content(error_schema),
                        },
                    },
                },
            },
            "/v1/candidate/runs/{run_id}/status": {
                "parameters": [{
                    "name": "run_id", "in": "path", "required": True,
                    "schema": {
                        "type": "string", "minLength": 1, "maxLength": 200,
                        "pattern": "^[A-Za-z0-9][A-Za-z0-9._:@+-]*$",
                    },
                }],
                "get": {
                    "operationId": "getCandidateRunStatus",
                    "security": [{"bearerAuth": []}],
                    "responses": {
                        "200": {
                            "description": "Read-only owner-scoped durable status snapshot",
                            "content": content({
                                "type": "object",
                                "required": ["schema_version", "run_id", "state_version",
                                             "phase", "waiting_for_human", "terminal"],
                                "properties": {
                                    "schema_version": {"type": "integer", "const": 1},
                                    "run_id": {"type": "string", "minLength": 1},
                                    "state_version": {"type": "integer", "minimum": 0, "maximum": MAX_SQLITE_STATE_VERSION},
                                    "phase": {"type": "string", "enum": [p.value for p in CareerLoopPhase]},
                                    "waiting_for_human": {"type": "boolean"},
                                    "terminal": {"type": "boolean"},
                                },
                                "additionalProperties": False,
                            }),
                        },
                        **common_responses,
                        "405": {
                            "description": "Only GET is allowed",
                            "content": content(error_schema),
                        },
                    },
                },
            },
            "/v1/candidate/runs/{run_id}/approval": {
                "parameters": [{
                    "name": "run_id", "in": "path", "required": True,
                    "schema": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 200,
                        "pattern": "^[A-Za-z0-9][A-Za-z0-9._:@+-]*$",
                    },
                }],
                "get": {
                    "operationId": "getCandidateApprovalPrompt",
                    "security": [{"bearerAuth": []}],
                    "responses": {
                        "200": {
                            "description": "Pending candidate approval prompt",
                            "content": content(prompt_schema),
                        },
                        **common_responses,
                        "409": {
                            "description": "Run has no ordinary approval prompt",
                            "content": content(error_schema),
                        },
                    },
                },
                "post": {
                    "operationId": "submitCandidateApproval",
                    "security": [{"bearerAuth": []}],
                    "requestBody": {
                        "required": True,
                        "content": content(submission_schema),
                    },
                    "responses": {
                        "200": {
                            "description": "Approval accepted and loop resumed",
                            "content": content({
                                "type": "object",
                                "required": ["run_id", "phase"],
                                "properties": {
                                    "run_id": {"type": "string"},
                                    "phase": {"type": "string"},
                                },
                                "additionalProperties": False,
                            }),
                        },
                        **common_responses,
                        "415": {
                            "description": "Request body is not application/json",
                            "content": content(error_schema),
                        },
                        "409": {
                            "description": "Approval conflicts with durable state",
                            "content": content(error_schema),
                        },
                    },
                },
            },
            "/v1/candidate/runs/{run_id}/continue": {
                "parameters": [{
                    "name": "run_id", "in": "path", "required": True,
                    "schema": {
                        "type": "string", "minLength": 1, "maxLength": 200,
                        "pattern": "^[A-Za-z0-9][A-Za-z0-9._:@+-]*$",
                    },
                }],
                "post": {
                    "operationId": "continueCandidateRun",
                    "security": [{"bearerAuth": []}],
                    "responses": {
                        "200": {
                            "description": "Persisted non-human phase continued",
                            "content": content({
                                "type": "object",
                                "required": ["run_id", "phase"],
                                "properties": {
                                    "run_id": {"type": "string"},
                                    "phase": {"type": "string"},
                                },
                                "additionalProperties": False,
                            }),
                        },
                        **common_responses,
                        "409": {
                            "description": (
                                "Run is waiting for human action or another worker "
                                "holds its execution lease"
                            ),
                            "content": content(recovery_conflict_schema),
                        },
                    },
                },
            },
            "/v1/candidate/runs/{run_id}/application-reconciliation": {
                "parameters": [{
                    "name": "run_id", "in": "path", "required": True,
                    "schema": {
                        "type": "string", "minLength": 1, "maxLength": 200,
                        "pattern": "^[A-Za-z0-9][A-Za-z0-9._:@+-]*$",
                    },
                }],
                "post": {
                    "operationId": "resolveCandidateApplicationReconciliation",
                    "security": [{"bearerAuth": []}],
                    "requestBody": {"required": True, "content": content(reconciliation_schema)},
                    "responses": {
                        "200": {
                            "description": "Provider-verified outcome persisted and loop continued",
                            "content": content({
                                "type": "object", "required": ["run_id", "phase"],
                                "properties": {
                                    "run_id": {"type": "string"},
                                    "phase": {"type": "string"},
                                },
                                "additionalProperties": False,
                            }),
                        },
                        **common_responses,
                        "409": {
                            "description": (
                                "Observed state is stale or another execution owns the run"
                            ),
                            "content": content(approval_conflict_schema),
                        },
                        "405": {"description": "Only POST is allowed", "content": content(error_schema)},
                        "415": {"description": "Request body is not application/json", "content": content(error_schema)},
                    },
                },
            },
            "/v1/candidate/runs/{run_id}/message-reconciliation": {
                "parameters": [{
                    "name": "run_id", "in": "path", "required": True,
                    "schema": {
                        "type": "string", "minLength": 1, "maxLength": 200,
                        "pattern": "^[A-Za-z0-9][A-Za-z0-9._:@+-]*$",
                    },
                }],
                "post": {
                    "operationId": "resolveCandidateMessageReconciliation",
                    "security": [{"bearerAuth": []}],
                    "requestBody": {
                        "required": True,
                        "content": content(message_reconciliation_schema),
                    },
                    "responses": {
                        "200": {
                            "description": "Provider-verified outcome persisted and loop continued",
                            "content": content({
                                "type": "object", "required": ["run_id", "phase"],
                                "properties": {
                                    "run_id": {"type": "string"},
                                    "phase": {"type": "string"},
                                },
                                "additionalProperties": False,
                            }),
                        },
                        **common_responses,
                        "409": {
                            "description": (
                                "Observed state is stale or another execution owns the run"
                            ),
                            "content": content(approval_conflict_schema),
                        },
                        "405": {
                            "description": "Only POST is allowed",
                            "content": content(error_schema),
                        },
                        "415": {
                            "description": "Request body is not application/json",
                            "content": content(error_schema),
                        },
                    },
                },
            },
            "/v1/candidate/runs/{run_id}/interview-reconciliation": {
                "parameters": [{
                    "name": "run_id", "in": "path", "required": True,
                    "schema": {"type": "string", "minLength": 1, "maxLength": 200,
                               "pattern": "^[A-Za-z0-9][A-Za-z0-9._:@+-]*$"},
                }],
                "post": {
                    "operationId": "resolveCandidateInterviewReconciliation",
                    "security": [{"bearerAuth": []}],
                    "requestBody": {"required": True,
                                    "content": content(interview_reconciliation_schema)},
                    "responses": {
                        "200": {"description": "Provider-verified outcome persisted and loop continued",
                                "content": content({"type": "object",
                                    "required": ["run_id", "phase"],
                                    "properties": {"run_id": {"type": "string"},
                                                   "phase": {"type": "string"}},
                                    "additionalProperties": False})},
                        **common_responses,
                        "409": {"description": "Observed state is stale or another execution owns the run",
                                "content": content(approval_conflict_schema)},
                        "405": {"description": "Only POST is allowed", "content": content(error_schema)},
                        "415": {"description": "Request body is not application/json", "content": content(error_schema)},
                    },
                },
            },
        },
    }
    application_schema = document["paths"]["/v1/candidate/applications"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]["properties"]["items"]["items"]
    document["paths"]["/v1/candidate/application"] = {"get": {
        "operationId": "getCandidateApplication", "security": [{"bearerAuth": []}],
        "parameters": [{"name": "application_id", "in": "query", "required": True,
                        "description": "Opaque application identity; no other or duplicate parameters accepted",
                        "schema": {"type": "string", "minLength": 1, "maxLength": 200}}],
        "responses": {
            "200": {"description": "Read-only owned application snapshot",
                    "headers": {"Cache-Control": {"schema": {"const": "no-store"}}},
                    "content": content({"type": "object", "additionalProperties": False,
                        "required": ["schema_version", "application"],
                        "properties": {"schema_version": {"const": 1}, "application": application_schema}})},
            **common_responses,
            "404": {"description": "Missing or foreign application", "content": content(error_schema)},
            "405": {"description": "Only GET is allowed", "headers": {"Allow": {"schema": {"const": "GET"}}}, "content": content(error_schema)},
        }}}
    detail = document["paths"]["/v1/candidate/application"]["get"]
    statuses = {"type": "string", "enum": ["saved", "applied", "interview", "offer", "rejected", "withdrawn"]}
    document["paths"]["/v1/candidate/application/history"] = {"get": {
        **detail, "operationId": "getCandidateApplicationHistory",
        "responses": {**detail["responses"], "200": {
            "description": "Bounded read-only owned lifecycle history; no notes or private metadata",
            "headers": {"Cache-Control": {"schema": {"const": "no-store"}}},
            "content": content({"type": "object", "additionalProperties": False,
                "required": ["schema_version", "application_id", "state_version", "items"],
                "properties": {"schema_version": {"const": 1},
                    "application_id": {"type": "string", "minLength": 1, "maxLength": 200},
                    "state_version": {"type": "integer", "minimum": 1},
                    "items": {"type": "array", "maxItems": 4, "items": {
                        "type": "object", "additionalProperties": False,
                        "required": ["sequence", "from_status", "to_status", "occurred_at"],
                        "properties": {"sequence": {"type": "integer", "minimum": 0},
                            "from_status": statuses, "to_status": statuses,
                            "occurred_at": {"type": "string", "format": "date-time"}}}}}})}}}}
    event_properties = {
        "event_id": {"type": "string", "minLength": 1, "maxLength": 200,
                     "pattern": "^[A-Za-z0-9][A-Za-z0-9._:@+-]*$"},
        "employer_name": {"type": "string"}, "location": {"type": "string"},
        "event_type": {"type": "string", "enum": ["interview", "trial_day", "phone_call", "video_call", "other"]},
        "status": {"type": "string", "enum": ["proposed", "accepted", "declined", "reschedule_requested", "cancelled"]},
        "state_version": {"type": "integer", "minimum": 1},
        "start_at": {"type": "string", "format": "date-time"},
        "end_at": {"type": ["string", "null"], "format": "date-time"},
        "local_date": {"type": "string", "format": "date"},
        "local_end_date": {"type": ["string", "null"], "format": "date"},
        "local_start_time": {"type": "string", "pattern": r"^\d{2}:\d{2}:\d{2}(\.\d{6})?$"},
        "local_end_time": {"type": ["string", "null"], "pattern": r"^\d{2}:\d{2}:\d{2}(\.\d{6})?$"},
        "timezone_name": {"type": "string"},
        "utc_offset": {"type": "string", "pattern": r"^[+-]\d{2}:\d{2}(:\d{2})?$"},
        "end_utc_offset": {"type": ["string", "null"], "pattern": r"^[+-]\d{2}:\d{2}(:\d{2})?$"},
    }
    document["paths"]["/v1/candidate/schedule-event"] = {"get": {
        "operationId": "getCandidateScheduleEvent", "security": [{"bearerAuth": []}],
        "parameters": [{"name": "event_id", "in": "query", "required": True,
                        "description": "Exact event identity; no duplicate or other parameters accepted",
                        "schema": event_properties["event_id"]}],
        "responses": {**detail["responses"],
            "404": {"description": "Missing or foreign event", "content": content(error_schema)},
            "200": {"description": "Read-only owned event with exact UTC and local times; no calendar actions",
                "headers": {"Cache-Control": {"schema": {"const": "no-store"}}},
                "content": content({"type": "object", "additionalProperties": False,
                    "required": ["schema_version", "event"], "properties": {
                        "schema_version": {"const": 1}, "event": {"type": "object",
                            "additionalProperties": False, "required": list(event_properties),
                            "properties": event_properties}}})}}}}
    schedule_detail = document["paths"]["/v1/candidate/schedule-event"]["get"]
    document["paths"]["/v1/candidate/schedule-events"] = {"get": {
        "operationId": "listCandidateScheduleEvents", "security": [{"bearerAuth": []}],
        "parameters": [
            {"name": "limit", "in": "query", "schema": {"type": "integer", "minimum": 1, "maximum": 100, "default": 25}},
            {"name": "after", "in": "query", "description": "Exclusive event-ID cursor, not an ownership credential",
             "schema": event_properties["event_id"]},
            {"name": "status", "in": "query", "description": "Optional lifecycle status filter preserved across pages",
             "schema": event_properties["status"]}],
        "responses": {**common_responses,
            "405": schedule_detail["responses"]["405"],
            "200": {"description": "Bounded read-only owned events in event-ID order; no calendar actions",
                "headers": {"Cache-Control": {"schema": {"const": "no-store"}}},
                "content": content({"type": "object", "additionalProperties": False,
                    "required": ["schema_version", "items", "next_after"], "properties": {
                        "schema_version": {"const": 1},
                        "items": {"type": "array", "maxItems": 100, "items": {
                            "type": "object", "additionalProperties": False,
                            "required": list(event_properties), "properties": event_properties}},
                        "next_after": {**event_properties["event_id"], "type": ["string", "null"]}}})}}}}

    action_event_schema = {
        "type": "object",
        "additionalProperties": False,
        "required": list(event_properties),
        "properties": event_properties,
    }
    schedule_action_item = {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "action_kind", "operation_status", "source_state_version",
            "action_fingerprint", "event", "target"
        ],
        "properties": {
            "action_kind": {
                "type": "string",
                "enum": ["accept", "decline", "reschedule"],
            },
            "operation_status": {
                "type": "string",
                "enum": ["in_progress", "reconciliation_required"],
            },
            "source_state_version": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_SQLITE_STATE_VERSION,
            },
            "action_fingerprint": {
                "type": "string",
                "pattern": "^[0-9a-f]{64}$",
            },
            "event": action_event_schema,
            "target": {
                "type": "object",
                "additionalProperties": False,
                "required": ["start_at", "end_at", "timezone_name"],
                "properties": {
                    "start_at": {"type": "string", "format": "date-time"},
                    "end_at": {"type": ["string", "null"], "format": "date-time"},
                    "timezone_name": {"type": "string"},
                },
            },
        },
    }
    document["paths"]["/v1/candidate/schedule-actions"] = {"get": {
        "operationId": "listCandidateScheduleActions",
        "security": [{"bearerAuth": []}],
        "parameters": [
            {
                "name": "limit",
                "in": "query",
                "schema": {"type": "integer", "minimum": 1, "maximum": 100, "default": 25},
            },
            {
                "name": "after",
                "in": "query",
                "description": "Exclusive event-ID cursor; it is not an ownership credential",
                "schema": event_properties["event_id"],
            },
        ],
        "responses": {
            **common_responses,
            "405": schedule_detail["responses"]["405"],
            "200": {
                "description": (
                    "Bounded read-only active owner-scoped calendar actions. "
                    "No provider I/O or writes; operation and provider identifiers are omitted."
                ),
                "headers": {"Cache-Control": {"schema": {"const": "no-store"}}},
                "content": content({
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["schema_version", "items", "next_after"],
                    "properties": {
                        "schema_version": {"const": 1},
                        "items": {
                            "type": "array",
                            "maxItems": 100,
                            "items": schedule_action_item,
                        },
                        "next_after": {
                            **event_properties["event_id"],
                            "type": ["string", "null"],
                        },
                    },
                }),
            },
        },
    }}
    document["paths"]["/v1/candidate/schedule-actions/reconcile"] = {
        "post": {
            "operationId": "reconcileCandidateScheduleAction",
            "security": [{"bearerAuth": []}],
            "requestBody": {
                "required": True,
                "content": content({
                    "type": "object",
                    "additionalProperties": False,
                    "required": [
                        "schema_version", "event_id", "action_kind",
                        "source_state_version", "action_fingerprint", "confirm_completed",
                    ],
                    "properties": {
                        "schema_version": {"const": 1},
                        "event_id": event_properties["event_id"],
                        "action_kind": {"type": "string", "enum": ["accept", "decline", "reschedule"]},
                        "source_state_version": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": MAX_SQLITE_STATE_VERSION,
                        },
                        "action_fingerprint": {
                            "type": "string",
                            "pattern": "^[0-9a-f]{64}$",
                        },
                        "confirm_completed": {"const": True},
                    },
                }),
            },
            "responses": {
                **common_responses,
                "405": {
                    "description": "Only POST is allowed",
                    "headers": {"Allow": {"schema": {"const": "POST"}}},
                    "content": content(error_schema),
                },
                "409": {
                    "description": "The exact calendar action is stale or provider evidence is unavailable",
                    "content": content(error_schema),
                },
                "200": {
                    "description": (
                        "Candidate-confirmed calendar action reconciled only when the no-network "
                        "provider proves the exact action effect. No provider action is retried."
                    ),
                    "headers": {"Cache-Control": {"schema": {"const": "no-store"}}},
                    "content": content({
                        "type": "object",
                        "additionalProperties": False,
                        "required": [
                            "schema_version", "action_kind", "operation_status", "event"
                        ],
                        "properties": {
                            "schema_version": {"const": 1},
                            "action_kind": {"type": "string", "enum": ["accept", "decline", "reschedule"]},
                            "operation_status": {"const": "succeeded"},
                            "event": action_event_schema,
                        },
                    }),
                },
            },
        },
    }
    return document
