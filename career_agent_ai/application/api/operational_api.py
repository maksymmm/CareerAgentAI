"""Read-only production operational API with a dependency-free WSGI adapter."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Mapping
from urllib.parse import parse_qs

from career_agent_ai.application.career.autonomous_loop_models import CareerLoopPhase
from career_agent_ai.application.external_actions.external_action_operation import (
    ExternalActionStatus,
)
from career_agent_ai.application.observability import OperationalProbe


_DEFAULT_ISSUE_LIMIT = 100
_MAX_ISSUE_LIMIT = 200
_MAX_ISSUE_OFFSET = 10_000
_PUBLIC_DETAIL_FIELDS = frozenset({
    "status",
    "phase",
    "execution_lease_state",
})
_PUBLIC_ISSUE_TYPES = frozenset({
    "external_action_reconciliation_required",
    "external_action_failed",
    "external_action_stuck_in_progress",
    "external_action_stale_prepared",
    "career_loop_failed",
    "career_loop_stuck",
    "career_loop_execution_lease_expired",
    "career_loop_execution_lease_malformed",
})


class OperationalApiService:
    """Expose JSON-safe health and durable-work observations."""

    def __init__(
        self,
        probe: OperationalProbe,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._probe = probe
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def health(self) -> dict[str, Any]:
        """Return a minimal liveness payload without exposing secrets."""
        return {"status": "ok"}

    def issues(
        self,
        *,
        stale_after_seconds: int,
        limit: int = _DEFAULT_ISSUE_LIMIT,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Return one bounded page of failed, ambiguous, and stuck work."""
        if (
            not isinstance(stale_after_seconds, int)
            or isinstance(stale_after_seconds, bool)
            or stale_after_seconds < 1
            or stale_after_seconds > 604_800
        ):
            raise ValueError("stale_after_seconds must be between 1 and 604800.")
        if (
            not isinstance(limit, int)
            or isinstance(limit, bool)
            or limit < 1
            or limit > _MAX_ISSUE_LIMIT
        ):
            raise ValueError(f"limit must be between 1 and {_MAX_ISSUE_LIMIT}.")
        if (
            not isinstance(offset, int)
            or isinstance(offset, bool)
            or offset < 0
            or offset > _MAX_ISSUE_OFFSET
        ):
            raise ValueError(f"offset must be between 0 and {_MAX_ISSUE_OFFSET}.")
        now = self._clock()
        if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("operational API clock must return a timezone-aware datetime.")
        now = now.astimezone(timezone.utc)
        all_issues = self._probe.inspect(
            now=now,
            stale_after_seconds=stale_after_seconds,
        )
        issue_count = len(all_issues)
        page = all_issues[offset : offset + limit]
        next_position = offset + len(page)
        has_more = next_position < issue_count and next_position < _MAX_ISSUE_OFFSET
        return {
            "generated_at": now.isoformat(),
            "issue_count": issue_count,
            "has_more": has_more,
            "next_offset": next_position if has_more else None,
            "issues": [
                {
                    "issue_type": issue.issue_type,
                    "entity_id": issue.entity_id,
                    "severity": issue.severity.value,
                    "updated_at": issue.updated_at.astimezone(timezone.utc).isoformat(),
                    "details": dict(issue.details),
                }
                for issue in page
            ],
        }


class OperationalWSGIApp:
    """Serve the read-only operational API using the standard WSGI contract."""

    def __init__(self, service: OperationalApiService, *, bearer_token: str) -> None:
        token_bytes = self.validate_bearer_token(bearer_token)
        self._service = service
        self._bearer_token = token_bytes

    @staticmethod
    def validate_bearer_token(bearer_token: str) -> bytes:
        """Validate and encode an operational API bearer token."""
        if not isinstance(bearer_token, str):
            raise TypeError("bearer_token must be text.")
        if len(bearer_token) < 32 or len(bearer_token) > 4096:
            raise ValueError("bearer_token must contain 32 to 4096 characters.")
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in bearer_token):
            raise ValueError("bearer_token contains forbidden control characters.")
        try:
            token_bytes = bearer_token.encode("ascii")
        except UnicodeEncodeError as exc:
            raise ValueError("bearer_token must contain ASCII characters only.") from exc
        return token_bytes

    def _public_issue_page(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Replace private durable IDs with token-bound opaque references."""
        raw_issues = payload.get("issues")
        if not isinstance(raw_issues, list):
            raise TypeError("operational issue page must contain an issues list.")
        issue_count = payload.get("issue_count", len(raw_issues))
        has_more = payload.get("has_more", False)
        next_offset = payload.get("next_offset")
        generated_at = payload.get("generated_at")
        if (
            not isinstance(issue_count, int)
            or isinstance(issue_count, bool)
            or issue_count < len(raw_issues)
            or not isinstance(has_more, bool)
            or (next_offset is not None and (
                not isinstance(next_offset, int)
                or isinstance(next_offset, bool)
                or next_offset < len(raw_issues)
                or next_offset > _MAX_ISSUE_OFFSET
                or next_offset >= issue_count
            ))
            or has_more != (next_offset is not None)
            or not isinstance(generated_at, str)
        ):
            raise ValueError("operational issue page metadata is malformed.")
        try:
            generated = datetime.fromisoformat(generated_at)
        except ValueError as exc:
            raise ValueError("operational issue generation time is malformed.") from exc
        if generated.tzinfo is None or generated.utcoffset() is None:
            raise ValueError("operational issue generation time must be timezone-aware.")
        public_issues: list[dict[str, Any]] = []
        for issue in raw_issues:
            if not isinstance(issue, Mapping):
                raise TypeError("operational issue entry must be an object.")
            issue_type = issue.get("issue_type")
            entity_id = issue.get("entity_id")
            severity = issue.get("severity")
            updated_at = issue.get("updated_at")
            details = issue.get("details", {})
            if (
                not isinstance(issue_type, str)
                or not issue_type
                or issue_type not in _PUBLIC_ISSUE_TYPES
                or not isinstance(entity_id, str)
                or not entity_id
                or severity not in {"warning", "error"}
                or not isinstance(updated_at, str)
                or not isinstance(details, Mapping)
            ):
                raise ValueError("operational issue entry is malformed.")
            try:
                updated = datetime.fromisoformat(updated_at)
            except ValueError as exc:
                raise ValueError("operational issue timestamp is malformed.") from exc
            if updated.tzinfo is None or updated.utcoffset() is None:
                raise ValueError("operational issue timestamp must be timezone-aware.")
            # Validate the complete internal object before applying the public allowlist.
            json.dumps(dict(details), ensure_ascii=False, allow_nan=False)
            safe_details: dict[str, str] = {}
            for field in _PUBLIC_DETAIL_FIELDS:
                value = details.get(field)
                if value is not None:
                    if not isinstance(value, str):
                        raise TypeError("operational issue detail is malformed.")
                    if field == "status" and value not in {
                        item.value for item in ExternalActionStatus
                    }:
                        raise ValueError("operational action status is unknown.")
                    if field == "phase" and value not in {
                        item.value for item in CareerLoopPhase
                    }:
                        raise ValueError("operational career phase is unknown.")
                    if field == "execution_lease_state" and value not in {
                        "unclaimed",
                        "expired",
                        "malformed",
                    }:
                        raise ValueError("operational lease state is unknown.")
                    safe_details[field] = value
            reference_material = (
                b"career-agent-operational-issue-v1\0"
                + issue_type.encode("utf-8")
                + b"\0"
                + entity_id.encode("utf-8")
            )
            reference = hmac.new(
                self._bearer_token,
                reference_material,
                hashlib.sha256,
            ).hexdigest()[:24]
            public_issues.append({
                "issue_ref": "oi_" + reference,
                "issue_type": issue_type,
                "severity": severity,
                "updated_at": updated_at,
                "details": safe_details,
            })
        return {
            "generated_at": generated_at,
            "issue_count": issue_count,
            "has_more": has_more,
            "next_offset": next_offset,
            "issues": public_issues,
        }

    def __call__(
        self,
        environ: Mapping[str, Any],
        start_response: Callable[[str, list[tuple[str, str]]], Any],
    ) -> Iterable[bytes]:
        method = str(environ.get("REQUEST_METHOD", "GET")).upper()
        path = str(environ.get("PATH_INFO", ""))
        try:
            if method != "GET":
                return self._respond(
                    start_response,
                    "405 Method Not Allowed",
                    {"error": "method_not_allowed"},
                    extra_headers=[("Allow", "GET")],
                )
            if path == "/healthz":
                return self._respond(start_response, "200 OK", self._service.health())
            if path == "/v1/operational/issues":
                authorization = str(environ.get("HTTP_AUTHORIZATION", ""))
                scheme, separator, credentials = authorization.partition(" ")
                supplied = (
                    credentials
                    if separator and scheme.casefold() == "bearer"
                    else ""
                )
                try:
                    supplied_bytes = supplied.encode("ascii")
                except UnicodeEncodeError:
                    supplied_bytes = b""
                exact_match = hmac.compare_digest(supplied_bytes, self._bearer_token)
                token_length = len(self._bearer_token)
                prefix = supplied_bytes[:-token_length]
                suffix = supplied_bytes[-token_length:]
                spaced_match = hmac.compare_digest(suffix, self._bearer_token)
                spaced_match = spaced_match and bool(prefix) and not prefix.strip(b" ")
                if not (exact_match or spaced_match):
                    return self._respond(
                        start_response,
                        "401 Unauthorized",
                        {"error": "unauthorized"},
                        extra_headers=[("WWW-Authenticate", "Bearer")],
                    )
                query = parse_qs(
                    str(environ.get("QUERY_STRING", "")),
                    keep_blank_values=True,
                    max_num_fields=20,
                )
                values = query.get("stale_after_seconds", ["3600"])
                if len(values) != 1:
                    raise ValueError("stale_after_seconds must be supplied at most once.")
                try:
                    stale = int(values[0])
                except (TypeError, ValueError) as exc:
                    raise ValueError("stale_after_seconds must be an integer.") from exc
                if stale < 1 or stale > 604_800:
                    raise ValueError(
                        "stale_after_seconds must be between 1 and 604800."
                    )
                limit_values = query.get("limit", [str(_DEFAULT_ISSUE_LIMIT)])
                if len(limit_values) != 1:
                    raise ValueError("limit must be supplied at most once.")
                try:
                    limit = int(limit_values[0])
                except (TypeError, ValueError) as exc:
                    raise ValueError("limit must be an integer.") from exc
                if limit < 1 or limit > _MAX_ISSUE_LIMIT:
                    raise ValueError(f"limit must be between 1 and {_MAX_ISSUE_LIMIT}.")
                offset_values = query.get("offset", ["0"])
                if len(offset_values) != 1:
                    raise ValueError("offset must be supplied at most once.")
                try:
                    offset = int(offset_values[0])
                except (TypeError, ValueError) as exc:
                    raise ValueError("offset must be an integer.") from exc
                if offset < 0 or offset > _MAX_ISSUE_OFFSET:
                    raise ValueError(
                        f"offset must be between 0 and {_MAX_ISSUE_OFFSET}."
                    )
                try:
                    payload = self._service.issues(
                        stale_after_seconds=stale,
                        limit=limit,
                        offset=offset,
                    )
                    public_payload = self._public_issue_page(payload)
                    return self._respond(
                        start_response,
                        "200 OK",
                        public_payload,
                    )
                except Exception:
                    return self._respond(
                        start_response,
                        "500 Internal Server Error",
                        {"error": "internal_error"},
                    )
            return self._respond(
                start_response,
                "404 Not Found",
                {"error": "not_found"},
            )
        except ValueError as exc:
            return self._respond(
                start_response,
                "400 Bad Request",
                {"error": "invalid_request", "message": str(exc)[:500]},
            )

    @staticmethod
    def _respond(
        start_response: Callable[[str, list[tuple[str, str]]], Any],
        status: str,
        payload: Mapping[str, Any],
        *,
        extra_headers: list[tuple[str, str]] | None = None,
    ) -> tuple[bytes]:
        body = json.dumps(
            dict(payload),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        headers = [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"),
        ]
        if extra_headers:
            headers.extend(extra_headers)
        start_response(status, headers)
        return (body,)


def openapi_document() -> dict[str, Any]:
    """Return the OpenAPI 3.1 contract for the read-only operational endpoints."""
    issue_schema = {
        "type": "object",
        "required": ["issue_ref", "issue_type", "severity", "updated_at", "details"],
        "properties": {
            "issue_ref": {
                "type": "string",
                "pattern": "^oi_[0-9a-f]{24}$",
            },
            "issue_type": {
                "type": "string",
                "enum": sorted(_PUBLIC_ISSUE_TYPES),
            },
            "severity": {"type": "string", "enum": ["warning", "error"]},
            "updated_at": {"type": "string", "format": "date-time"},
            "details": {
                "type": "object",
                "properties": {
                    "status": {
                        "type": "string",
                        "enum": [item.value for item in ExternalActionStatus],
                    },
                    "phase": {
                        "type": "string",
                        "enum": [item.value for item in CareerLoopPhase],
                    },
                    "execution_lease_state": {
                        "type": "string",
                        "enum": ["unclaimed", "expired", "malformed"],
                    },
                },
                "additionalProperties": False,
            },
        },
        "additionalProperties": False,
    }
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "CareerAgentAI Operational API",
            "version": "1.0.0",
        },
        "components": {
            "securitySchemes": {
                "bearerAuth": {
                    "type": "http",
                    "scheme": "bearer",
                }
            }
        },
        "paths": {
            "/healthz": {
                "get": {
                    "operationId": "health",
                    "responses": {
                        "200": {
                            "description": "Process is alive",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": ["status"],
                                        "properties": {
                                            "status": {"type": "string", "const": "ok"}
                                        },
                                        "additionalProperties": False,
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/v1/operational/issues": {
                "get": {
                    "operationId": "listOperationalIssues",
                    "security": [{"bearerAuth": []}],
                    "parameters": [
                        {
                            "name": "stale_after_seconds",
                            "in": "query",
                            "required": False,
                            "schema": {
                                "type": "integer",
                                "minimum": 1,
                                "maximum": 604800,
                                "default": 3600,
                            },
                        },
                        {
                            "name": "limit",
                            "in": "query",
                            "required": False,
                            "schema": {
                                "type": "integer",
                                "minimum": 1,
                                "maximum": 200,
                                "default": 100,
                            },
                        },
                        {
                            "name": "offset",
                            "in": "query",
                            "required": False,
                            "schema": {
                                "type": "integer",
                                "minimum": 0,
                                "maximum": 10000,
                                "default": 0,
                            },
                        },
                    ],
                    "responses": {
                        "200": {
                            "description": "Operational issues",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": [
                                            "generated_at",
                                            "issue_count",
                                            "has_more",
                                            "next_offset",
                                            "issues",
                                        ],
                                        "properties": {
                                            "generated_at": {
                                                "type": "string",
                                                "format": "date-time",
                                            },
                                            "issue_count": {
                                                "type": "integer",
                                                "minimum": 0,
                                            },
                                            "has_more": {"type": "boolean"},
                                            "next_offset": {
                                                "type": ["integer", "null"],
                                                "minimum": 0,
                                                "maximum": 10000,
                                            },
                                            "issues": {
                                                "type": "array",
                                                "items": issue_schema,
                                            },
                                        },
                                        "additionalProperties": False,
                                    }
                                }
                            },
                        },
                        "400": {"description": "Invalid query input"},
                        "401": {"description": "Missing or invalid bearer token"},
                        "500": {
                            "description": "Sanitized internal operational error",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": ["error"],
                                        "properties": {
                                            "error": {
                                                "type": "string",
                                                "const": "internal_error",
                                            }
                                        },
                                        "additionalProperties": False,
                                    }
                                }
                            },
                        },
                    },
                }
            },
        },
    }
