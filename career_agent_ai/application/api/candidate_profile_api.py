"""Authenticated candidate profile API wrapper."""

from __future__ import annotations

import json
from typing import Any, Callable, Iterable, Mapping

from career_agent_ai.application.storage.sqlite_candidate_profile import (
    CandidateProfileConflictError,
    SQLiteCandidateProfileRepository,
)


class CandidateProfileWSGIApp:
    """Expose owner-scoped profile read/update without changing run endpoints."""

    MAX_BODY_BYTES = 150_000

    def __init__(
        self,
        app: Callable[..., Iterable[bytes]],
        *,
        database_path: str,
        resolve_bearer: Callable[[str], str | None],
    ) -> None:
        self._app = app
        self._database_path = database_path
        self._resolve_bearer = resolve_bearer

    def __call__(
        self, environ: Mapping[str, Any], start_response: Callable[..., Any]
    ) -> Iterable[bytes]:
        """Authenticate and serve the exact profile route, delegating all others."""
        if environ.get("PATH_INFO") != "/v1/candidate/profile":
            return self._app(environ, start_response)
        method = environ.get("REQUEST_METHOD")
        if method not in {"GET", "PUT"}:
            return self._respond(
                start_response, "405 Method Not Allowed",
                {"error": "method_not_allowed"}, [("Allow", "GET, PUT")],
            )
        authorization = environ.get("HTTP_AUTHORIZATION", "")
        if not isinstance(authorization, str):
            authorization = ""
        scheme, separator, credentials = authorization.partition(" ")
        token = credentials.strip() if separator and scheme.casefold() == "bearer" else ""
        try:
            user_id = self._resolve_bearer(token) if token else None
        except Exception:
            return self._respond(start_response, "500 Internal Server Error", {"error": "internal_error"})
        if not user_id:
            return self._respond(
                start_response, "401 Unauthorized", {"error": "unauthorized"},
                [("WWW-Authenticate", "Bearer")],
            )
        if environ.get("QUERY_STRING", ""):
            return self._respond(start_response, "400 Bad Request", {"error": "invalid_request"})
        repository = SQLiteCandidateProfileRepository(self._database_path)
        try:
            if method == "GET":
                return self._respond(start_response, "200 OK", repository.get(user_id=user_id))
            media_type = environ.get("CONTENT_TYPE", "")
            if not isinstance(media_type, str) or media_type.partition(";")[0].strip().casefold() != "application/json":
                return self._respond(start_response, "415 Unsupported Media Type", {"error": "unsupported_media_type"})
            payload = self._read_json(environ)
            if set(payload) != {"schema_version", "expected_version", "profile_text"}:
                raise ValueError("request body fields are invalid.")
            if type(payload["schema_version"]) is not int or payload["schema_version"] != 1:
                raise ValueError("schema_version must equal 1.")
            result = repository.save(
                user_id=user_id,
                profile_text=payload["profile_text"],
                expected_version=payload["expected_version"],
            )
            return self._respond(start_response, "200 OK", result)
        except CandidateProfileConflictError:
            return self._respond(start_response, "409 Conflict", {"error": "profile_conflict"})
        except (TypeError, ValueError, UnicodeError, json.JSONDecodeError):
            return self._respond(start_response, "400 Bad Request", {"error": "invalid_request"})
        except Exception:
            return self._respond(start_response, "500 Internal Server Error", {"error": "internal_error"})

    @classmethod
    def _read_json(cls, environ: Mapping[str, Any]) -> dict[str, Any]:
        """Read one bounded, exact-length UTF-8 JSON object with duplicate rejection."""
        raw_length = environ.get("CONTENT_LENGTH")
        if (not isinstance(raw_length, str) or not raw_length or len(raw_length) > 6\n                or not raw_length.isascii() or not raw_length.isdecimal()):
            raise ValueError("invalid content length.")
        length = int(raw_length)
        if not 1 <= length <= cls.MAX_BODY_BYTES:
            raise ValueError("request body length is invalid.")
        stream = environ.get("wsgi.input")
        if stream is None or not callable(getattr(stream, "read", None)):
            raise ValueError("request body is unavailable.")
        raw = stream.read(length)
        if not isinstance(raw, bytes) or len(raw) != length:
            raise ValueError("request body length does not match.")
        def unique_members(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            result: dict[str, Any] = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("duplicate JSON member.")
                result[key] = value
            return result
        payload = json.loads(
            raw.decode("utf-8", errors="strict"),
            object_pairs_hook=unique_members,
            parse_constant=lambda value: (_ for _ in ()).throw(ValueError("invalid JSON constant.")),
        )
        if not isinstance(payload, dict):
            raise ValueError("request body must be an object.")
        return payload

    @staticmethod
    def _respond(
        start_response: Callable[..., Any],
        status: str,
        payload: dict[str, Any],
        extra_headers: list[tuple[str, str]] | None = None,
    ) -> list[bytes]:
        """Return a bounded JSON response with no-store and nosniff headers."""
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        headers = [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"),
            ("Pragma", "no-cache"),
            ("X-Content-Type-Options", "nosniff"),
        ]
        if extra_headers:
            headers.extend(extra_headers)
        start_response(status, headers)
        return [body]


def candidate_profile_openapi_document() -> dict[str, Any]:
    """Return the standalone OpenAPI 3.1 contract for candidate profile storage."""
    return {
        "openapi": "3.1.0",
        "info": {"title": "CareerAgentAI Candidate Profile API", "version": "1.0.0"},
        "paths": {
            "/v1/candidate/profile": {
                "get": {
                    "operationId": "getCandidateProfile",
                    "security": [{"bearerAuth": []}],
                    "responses": {
                        "200": {"description": "Owned profile snapshot or empty version-zero profile"},
                        "401": {"description": "Missing or invalid candidate token"},
                        "500": {"description": "Sanitized storage failure"},
                    },
                },
                "put": {
                    "operationId": "saveCandidateProfile",
                    "security": [{"bearerAuth": []}],
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "additionalProperties": False,
                                    "required": ["schema_version", "expected_version", "profile_text"],
                                    "properties": {
                                        "schema_version": {"const": 1},
                                        "expected_version": {"type": "integer", "minimum": 0, "maximum": 9223372036854775807},
                                        "profile_text": {"type": "string", "minLength": 1, "maxLength": 12000},
                                    },
                                }
                            }
                        },
                    },
                    "responses": {
                        "200": {"description": "Persisted profile with incremented version"},
                        "400": {"description": "Invalid profile or request"},
                        "401": {"description": "Missing or invalid candidate token"},
                        "409": {"description": "Stale profile version"},
                        "415": {"description": "Unsupported media type"},
                        "500": {"description": "Sanitized storage failure"},
                    },
                },
            }
        },
        "components": {
            "securitySchemes": {
                "bearerAuth": {"type": "http", "scheme": "bearer"}
            }
        },
    }
