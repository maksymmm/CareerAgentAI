"""Read-only production operational API with a dependency-free WSGI adapter."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Mapping
from urllib.parse import parse_qs

from career_agent_ai.application.observability import OperationalIssuePage, OperationalProbe
from career_agent_ai.application.api.operational_recovery_ui import (
    operator_recovery_css,
    operator_recovery_html,
    operator_recovery_js,
)


class OperationalApiService:
    """Expose JSON-safe health and durable-work observations."""

    def __init__(
        self,
        probe: OperationalProbe,
        *,
        clock: Callable[[], datetime] | None = None,
        identity_key: bytes | None = None,
    ) -> None:
        if identity_key is None:
            identity_key = secrets.token_bytes(32)
        if not isinstance(identity_key, bytes) or not 32 <= len(identity_key) <= 4096:
            raise ValueError("identity_key must contain 32 to 4096 bytes.")
        self._probe = probe
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._identity_key = identity_key

    def _opaque_entity_id(self, issue_type: str, entity_id: str) -> str:
        """Return a stable per-operator reference without disclosing the durable ID."""
        value = json.dumps([issue_type, entity_id], separators=(",", ":")).encode("utf-8")
        digest = hmac.new(self._identity_key, value, hashlib.sha256).hexdigest()[:24]
        return f"{issue_type}:{digest}"

    @staticmethod
    def _public_details(issue: Any, *, now: datetime) -> dict[str, Any]:
        """Expose only bounded operational fields; never return persisted error text."""
        allowed = (
            "action_type",
            "status",
            "phase",
            "lease_state",
            "lease_expires_at",
            "reason",
        )
        details = {
            key: issue.details[key]
            for key in allowed
            if key in issue.details
        }
        if "error" in issue.details:
            details["error_present"] = issue.details["error"] is not None
        updated = issue.updated_at.astimezone(timezone.utc)
        details["age_seconds"] = max(0, int((now - updated).total_seconds()))
        return details

    def health(self) -> dict[str, Any]:
        """Return a minimal liveness payload without exposing secrets."""
        return {"status": "ok"}

    def issues(self, *, stale_after_seconds: int, limit: int = 100) -> dict[str, Any]:
        """Return a bounded, privacy-safe page of durable recovery observations."""
        if (
            not isinstance(stale_after_seconds, int)
            or isinstance(stale_after_seconds, bool)
            or stale_after_seconds < 1
            or stale_after_seconds > 604_800
        ):
            raise ValueError("stale_after_seconds must be between 1 and 604800.")
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500.")
        now = self._clock()
        if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("operational API clock must return a timezone-aware datetime.")
        now = now.astimezone(timezone.utc)
        inspect_page = getattr(self._probe, "inspect_page", None)
        if callable(inspect_page):
            page = inspect_page(
                now=now,
                stale_after_seconds=stale_after_seconds,
                limit=limit,
            )
            if not isinstance(page, OperationalIssuePage):
                raise TypeError("Operational probe returned an invalid issue page.")
            issues = page.issues
            truncated = page.truncated
        else:
            issues = tuple(
                self._probe.inspect(
                    now=now,
                    stale_after_seconds=stale_after_seconds,
                )
            )
            truncated = len(issues) > limit
            issues = issues[:limit]
        return {
            "generated_at": now.isoformat(),
            "truncated": truncated,
            "issues": [
                {
                    "issue_type": issue.issue_type,
                    "entity_id": self._opaque_entity_id(
                        issue.issue_type, issue.entity_id
                    ),
                    "severity": issue.severity.value,
                    "updated_at": issue.updated_at.astimezone(timezone.utc).isoformat(),
                    "details": self._public_details(issue, now=now),
                }
                for issue in issues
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
            recovery_assets = {
                "/operator/recovery": ("text/html; charset=utf-8", operator_recovery_html),
                "/operator/recovery.js": ("text/javascript; charset=utf-8", operator_recovery_js),
                "/operator/recovery.css": ("text/css; charset=utf-8", operator_recovery_css),
            }
            if path in recovery_assets:
                content_type, asset = recovery_assets[path]
                return self._respond_asset(
                    start_response, "200 OK", asset(), content_type=content_type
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
                limit_values = query.get("limit", ["100"])
                if len(limit_values) != 1:
                    raise ValueError("limit must be supplied at most once.")
                try:
                    limit = int(limit_values[0])
                except (TypeError, ValueError) as exc:
                    raise ValueError("limit must be an integer.") from exc
                if limit < 1 or limit > 500:
                    raise ValueError("limit must be between 1 and 500.")
                try:
                    payload = self._service.issues(stale_after_seconds=stale, limit=limit)
                    return self._respond(
                        start_response,
                        "200 OK",
                        payload,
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
    def _respond_asset(
        start_response: Callable[[str, list[tuple[str, str]]], Any],
        status: str,
        body: bytes,
        *,
        content_type: str,
    ) -> tuple[bytes]:
        """Serve same-origin static recovery assets under a restrictive CSP."""
        headers = [
            ("Content-Type", content_type),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"),
            ("Pragma", "no-cache"),
            ("X-Content-Type-Options", "nosniff"),
            ("X-Frame-Options", "DENY"),
            ("Referrer-Policy", "no-referrer"),
            ("Cross-Origin-Resource-Policy", "same-origin"),
            (
                "Content-Security-Policy",
                "default-src 'none'; script-src 'self'; style-src 'self'; "
                "connect-src 'self'; base-uri 'none'; form-action 'none'; "
                "frame-ancestors 'none'; object-src 'none'",
            ),
        ]
        start_response(status, headers)
        return (body,)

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
        "required": ["issue_type", "entity_id", "severity", "updated_at", "details"],
        "properties": {
            "issue_type": {"type": "string"},
            "entity_id": {
                "type": "string",
                "pattern": "^[a-z0-9_]+:[0-9a-f]{24}$",
            },
            "severity": {"type": "string", "enum": ["warning", "error"]},
            "updated_at": {"type": "string", "format": "date-time"},
            "details": {
                "type": "object",
                "properties": {
                    "action_type": {"type": "string"},
                    "status": {"type": "string"},
                    "phase": {"type": "string"},
                    "lease_state": {
                        "type": "string",
                        "enum": ["expired", "missing_expiry", "invalid"],
                    },
                    "lease_expires_at": {"type": "string", "format": "date-time"},
                    "reason": {"type": "string", "enum": ["invalid_payload_json"]},
                    "error_present": {"type": "boolean"},
                    "age_seconds": {"type": "integer", "minimum": 0},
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
                                "maximum": 500,
                                "default": 100,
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
                                        "required": ["generated_at", "issues", "truncated"],
                                        "properties": {
                                            "generated_at": {
                                                "type": "string",
                                                "format": "date-time",
                                            },
                                            "truncated": {"type": "boolean"},
                                            "issues": {
                                                "type": "array",
                                                "maxItems": 500,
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
