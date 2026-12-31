"""Authenticated, owner-scoped candidate resume manager API."""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Iterable, Mapping

from career_agent_ai.application.storage.sqlite_candidate_resumes import (
    CandidateResumeConflictError,
    CandidateResumeNotFoundError,
    SQLiteCandidateResumeRepository,
)


class CandidateResumeWSGIApp:
    """Expose bounded resume CRUD without changing existing candidate routes."""

    MAX_BODY_BYTES = 210_000

    def __init__(
        self, app: Callable[..., Iterable[bytes]], *, database_path: str,
        resolve_bearer: Callable[[str], str | None],
    ) -> None:
        self._app = app
        self._database_path = database_path
        self._resolve_bearer = resolve_bearer

    def __call__(self, environ: Mapping[str, Any], start_response: Callable[..., Any]) -> Iterable[bytes]:
        path = environ.get("PATH_INFO", "")
        if path != "/v1/candidate/resumes" and not re.fullmatch(
            r"/v1/candidate/resumes/[0-9a-f]{32}", path if isinstance(path, str) else ""
        ):
            return self._app(environ, start_response)
        method = environ.get("REQUEST_METHOD")
        collection = path == "/v1/candidate/resumes"
        allowed = {"GET", "POST"} if collection else {"GET", "PUT", "DELETE"}
        if method not in allowed:
            return self._respond(start_response, "405 Method Not Allowed",
                                 {"error": "method_not_allowed"},
                                 [("Allow", ", ".join(sorted(allowed)))])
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
            return self._respond(start_response, "401 Unauthorized", {"error": "unauthorized"},
                                 [("WWW-Authenticate", "Bearer")])
        if environ.get("QUERY_STRING", ""):
            return self._respond(start_response, "400 Bad Request", {"error": "invalid_request"})
        repository = SQLiteCandidateResumeRepository(self._database_path)
        resume_id = path.rsplit("/", 1)[-1] if not collection else None
        try:
            if method == "GET" and collection:
                return self._respond(start_response, "200 OK", repository.list(user_id=user_id))
            if method == "GET":
                return self._respond(start_response, "200 OK",
                                     repository.get(user_id=user_id, resume_id=resume_id))
            media_type = environ.get("CONTENT_TYPE", "")
            if (not isinstance(media_type, str) or
                    media_type.partition(";")[0].strip().casefold() != "application/json"):
                return self._respond(start_response, "415 Unsupported Media Type",
                                     {"error": "unsupported_media_type"})
            payload = self._read_json(environ)
            if method == "POST":
                if set(payload) != {"schema_version", "title", "resume_text"}:
                    raise ValueError("request fields are invalid.")
                self._schema(payload)
                result = repository.create(user_id=user_id, title=payload["title"],
                                           resume_text=payload["resume_text"])
                return self._respond(start_response, "201 Created", result)
            self._schema(payload)
            if method == "PUT":
                if set(payload) != {"schema_version", "expected_version", "title", "resume_text"}:
                    raise ValueError("request fields are invalid.")
                result = repository.update(
                    user_id=user_id, resume_id=resume_id, title=payload["title"],
                    resume_text=payload["resume_text"], expected_version=payload["expected_version"],
                )
                return self._respond(start_response, "200 OK", result)
            if set(payload) != {"schema_version", "expected_version"}:
                raise ValueError("request fields are invalid.")
            repository.archive(user_id=user_id, resume_id=resume_id,
                               expected_version=payload["expected_version"])
            return self._respond(start_response, "200 OK", {"schema_version": 1, "archived": True})
        except CandidateResumeConflictError:
            return self._respond(start_response, "409 Conflict", {"error": "resume_conflict"})
        except CandidateResumeNotFoundError:
            return self._respond(start_response, "404 Not Found", {"error": "resume_not_found"})
        except (TypeError, ValueError, UnicodeError, json.JSONDecodeError):
            return self._respond(start_response, "400 Bad Request", {"error": "invalid_request"})
        except Exception:
            return self._respond(start_response, "500 Internal Server Error", {"error": "internal_error"})

    @staticmethod
    def _schema(payload: dict[str, Any]) -> None:
        if type(payload.get("schema_version")) is not int or payload["schema_version"] != 1:
            raise ValueError("schema_version must equal 1.")

    @classmethod
    def _read_json(cls, environ: Mapping[str, Any]) -> dict[str, Any]:
        raw_length = environ.get("CONTENT_LENGTH")
        if (not isinstance(raw_length, str) or not raw_length or len(raw_length) > 6
                or not raw_length.isascii() or not raw_length.isdecimal()):
            raise ValueError("invalid content length.")
        length = int(raw_length)
        if not 1 <= length <= cls.MAX_BODY_BYTES:
            raise ValueError("request body length is invalid.")
        stream = environ.get("wsgi.input")
        if stream is None or not callable(getattr(stream, "read", None)):
            raise ValueError("request body is unavailable.")
        raw = stream.read(length + 1)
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
            raw.decode("utf-8", errors="strict"), object_pairs_hook=unique_members,
            parse_constant=lambda value: (_ for _ in ()).throw(ValueError("invalid JSON constant.")),
        )
        if not isinstance(payload, dict):
            raise ValueError("request body must be an object.")
        return payload

    @staticmethod
    def _respond(start_response: Callable[..., Any], status: str, payload: dict[str, Any],
                 extra_headers: list[tuple[str, str]] | None = None) -> list[bytes]:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        headers = [("Content-Type", "application/json; charset=utf-8"),
                   ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                   ("Pragma", "no-cache"), ("X-Content-Type-Options", "nosniff")]
        if extra_headers:
            headers.extend(extra_headers)
        start_response(status, headers)
        return [body]


def candidate_resume_openapi_document() -> dict[str, Any]:
    """Return the standalone OpenAPI 3.1 contract for candidate resume management."""
    auth = [{"bearerAuth": []}]
    return {
        "openapi": "3.1.0",
        "info": {"title": "CareerAgentAI Candidate Resume API", "version": "1.0.0"},
        "paths": {
            "/v1/candidate/resumes": {
                "get": {"operationId": "listCandidateResumes", "security": auth,
                        "responses": {"200": {"description": "Owned active resume summaries"}}},
                "post": {
                    "operationId": "createCandidateResume", "security": auth,
                    "requestBody": {"required": True, "content": {"application/json": {
                        "schema": {"type": "object", "additionalProperties": False,
                                   "required": ["schema_version", "title", "resume_text"],
                                   "properties": {"schema_version": {"const": 1},
                                                  "title": {"type": "string", "maxLength": 120},
                                                  "resume_text": {"type": "string", "maxLength": 50000}}}}}},
                    "responses": {"201": {"description": "Created owner-scoped resume"},
                                  "400": {"description": "Invalid resume"}, "401": {"description": "Unauthorized"},
                                  "500": {"description": "Sanitized storage failure"}},
                },
            },
            "/v1/candidate/resumes/{resume_id}": {
                "parameters": [{"name": "resume_id", "in": "path", "required": True,
                                "schema": {"type": "string", "pattern": "^[0-9a-f]{32}$"}}],
                "get": {"operationId": "getCandidateResume", "security": auth,
                        "responses": {"200": {"description": "Owned resume"}, "404": {"description": "Not found"}}},
                "put": {"operationId": "updateCandidateResume", "security": auth,
                        "requestBody": {"required": True, "content": {"application/json": {
                            "schema": {"type": "object", "additionalProperties": False,
                                       "required": ["schema_version", "expected_version", "title", "resume_text"],
                                       "properties": {"schema_version": {"const": 1},
                                                      "expected_version": {"type": "integer", "minimum": 1},
                                                      "title": {"type": "string", "maxLength": 120},
                                                      "resume_text": {"type": "string", "maxLength": 50000}}}}}},
                        "responses": {"200": {"description": "Updated resume"}, "400": {"description": "Invalid resume"},
                                      "404": {"description": "Not found"}, "409": {"description": "Stale version"}}},
                "delete": {"operationId": "archiveCandidateResume", "security": auth,
                           "requestBody": {"required": True, "content": {"application/json": {
                               "schema": {"type": "object", "additionalProperties": False,
                                          "required": ["schema_version", "expected_version"],
                                          "properties": {"schema_version": {"const": 1},
                                                         "expected_version": {"type": "integer", "minimum": 1}}}}}},
                           "responses": {"200": {"description": "Archived resume"},
                                         "404": {"description": "Not found"}, "409": {"description": "Stale version"}}},
            },
        },
        "components": {"securitySchemes": {"bearerAuth": {"type": "http", "scheme": "bearer"}}},
    }
