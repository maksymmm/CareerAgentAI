from __future__ import annotations

from io import BytesIO
import json

import pytest

from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase

from career_agent_ai.application.api.candidate_profile_api import CandidateProfileWSGIApp
from career_agent_ai.application.storage.sqlite_candidate_profile import (
    CandidateProfileConflictError,
    SQLiteCandidateProfileRepository,
)


def _request(app, *, method="GET", body=None, token="candidate-token", path="/v1/candidate/profile", query="", content_type="application/json"):
    raw = b"" if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    environ = {
        "PATH_INFO": path,
        "REQUEST_METHOD": method,
        "QUERY_STRING": query,
        "HTTP_AUTHORIZATION": f"Bearer {token}" if token else "",
        "CONTENT_TYPE": content_type,
        "CONTENT_LENGTH": str(len(raw)),
        "wsgi.input": BytesIO(raw),
    }
    captured = {}
    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = headers
    body_bytes = b"".join(app(environ, start_response))
    return captured["status"], dict(captured["headers"]), json.loads(body_bytes) if body_bytes else None


class _Delegate:
    def __call__(self, environ, start_response):
        start_response("204 No Content", [("Content-Length", "0")])
        return [b""]


def _app(path):
    return CandidateProfileWSGIApp(
        _Delegate(), database_path=str(path),
        resolve_bearer=lambda token: "candidate-1" if token == "candidate-token" else None,
    )


def test_get_missing_profile_is_empty_and_does_not_create_database(tmp_path):
    path = tmp_path / "missing.sqlite"
    status, headers, body = _request(_app(path))
    assert status == "200 OK"
    assert body == {"schema_version": 1, "profile_text": "", "version": 0, "updated_at": None}
    assert not path.exists()
    assert dict(headers)["Cache-Control"] == "no-store"


def test_get_missing_file_uri_profile_is_empty_and_does_not_create_database(tmp_path):
    path = tmp_path / "missing-uri.sqlite"
    uri = f"file:{path.as_posix()}?mode=ro"
    repository = SQLiteCandidateProfileRepository(uri)
    assert repository.get(user_id="candidate-1") == {
        "schema_version": 1, "profile_text": "", "version": 0, "updated_at": None,
    }
    assert not path.exists()


def test_profile_round_trip_is_owner_scoped_and_versioned(tmp_path):
    path = tmp_path / "profiles.sqlite"
    app = _app(path)
    status, _, saved = _request(app, method="PUT", body={
        "schema_version": 1, "expected_version": 0,
        "profile_text": "  Python engineer\r\nBerlin  ",
    })
    assert status == "200 OK"
    assert saved["profile_text"] == "Python engineer\nBerlin"
    assert saved["version"] == 1
    assert _request(app)[2] == saved
    assert _request(app, token="other-token")[0] == "401 Unauthorized"


def test_stale_profile_update_conflicts_without_overwriting(tmp_path):
    app = _app(tmp_path / "profiles.sqlite")
    first = _request(app, method="PUT", body={
        "schema_version": 1, "expected_version": 0, "profile_text": "First profile",
    })
    second = _request(app, method="PUT", body={
        "schema_version": 1, "expected_version": 0, "profile_text": "Stale profile",
    })
    assert first[0] == "200 OK"
    assert second[0] == "409 Conflict"
    assert _request(app)[2]["profile_text"] == "First profile"


@pytest.mark.parametrize("body", [
    {"schema_version": 2, "expected_version": 0, "profile_text": "Valid"},
    {"schema_version": 1, "expected_version": True, "profile_text": "Valid"},
    {"schema_version": 1, "expected_version": -1, "profile_text": "Valid"},
    {"schema_version": 1, "expected_version": 0, "profile_text": ""},
    {"schema_version": 1, "expected_version": 0, "profile_text": "bad\x00text"},
    {"schema_version": 1, "expected_version": 0, "profile_text": "x" * 12001},
    {"schema_version": 1, "expected_version": 0, "profile_text": "Valid", "user_id": "victim"},
])
def test_invalid_profile_payload_is_rejected_without_writing(tmp_path, body):
    app = _app(tmp_path / "profiles.sqlite")
    status, _, _ = _request(app, method="PUT", body=body)
    assert status == "400 Bad Request"
    assert _request(app)[2]["version"] == 0


def test_profile_route_enforces_method_media_type_and_query_contract(tmp_path):
    app = _app(tmp_path / "profiles.sqlite")
    assert _request(app, method="POST")[0] == "405 Method Not Allowed"
    assert _request(app, method="PUT", body={}, content_type="text/plain")[0] == "415 Unsupported Media Type"
    assert _request(app, query="unexpected=1")[0] == "400 Bad Request"


def test_profile_api_delegates_other_routes_unchanged(tmp_path):
    app = _app(tmp_path / "profiles.sqlite")
    assert _request(app, path="/healthz")[0] == "204 No Content"


def test_repository_validates_unicode_and_version_boundaries(tmp_path):
    repository = SQLiteCandidateProfileRepository(str(tmp_path / "profiles.sqlite"))
    with pytest.raises(ValueError):
        repository.validate_profile_text("bad\ud800")
    with pytest.raises(TypeError):
        repository.validate_profile_text(123)
    with pytest.raises(ValueError):
        repository._validate_version(1 << 63)
    with pytest.raises(ValueError):
        repository._validate_version(True)


def test_repository_concurrent_stale_writes_are_serialized(tmp_path):
    path = str(tmp_path / "profiles.sqlite")
    repository = SQLiteCandidateProfileRepository(path)
    first = repository.save(user_id="candidate-1", profile_text="First", expected_version=0)
    with pytest.raises(CandidateProfileConflictError):
        repository.save(user_id="candidate-1", profile_text="Second", expected_version=0)
    assert repository.get(user_id="candidate-1") == first


def test_profile_openapi_publishes_owner_auth_and_optimistic_version_contract():
    from career_agent_ai.application.api.candidate_profile_api import candidate_profile_openapi_document

    document = candidate_profile_openapi_document()
    operation = document["paths"]["/v1/candidate/profile"]["put"]
    schema = operation["requestBody"]["content"]["application/json"]["schema"]
    assert operation["security"] == [{"bearerAuth": []}]
    assert schema["additionalProperties"] is False
    assert schema["properties"]["expected_version"]["maximum"] == (1 << 63) - 1
    assert "409" in operation["responses"]


def test_profile_put_rejects_duplicate_json_members(tmp_path):
    app = _app(tmp_path / "profiles.sqlite")
    raw = b'{"schema_version":1,"expected_version":0,"profile_text":"safe","profile_text":"overwritten"}'
    environ = {
        "PATH_INFO": "/v1/candidate/profile", "REQUEST_METHOD": "PUT",
        "QUERY_STRING": "", "HTTP_AUTHORIZATION": "Bearer candidate-token",
        "CONTENT_TYPE": "application/json", "CONTENT_LENGTH": str(len(raw)),
        "wsgi.input": BytesIO(raw),
    }
    captured = {}
    def start_response(status, headers):
        captured["status"] = status
    assert b"".join(app(environ, start_response))
    assert captured["status"] == "400 Bad Request"
    assert _request(app)[2]["version"] == 0


def test_profile_put_fails_closed_when_another_connection_holds_writer_lock(tmp_path):
    path = tmp_path / "profiles.sqlite"
    database = SQLiteDatabase(str(path))
    database.connection.execute("CREATE TABLE candidate_profiles (user_id TEXT PRIMARY KEY NOT NULL, profile_text TEXT NOT NULL, version INTEGER NOT NULL CHECK(version >= 1), updated_at TEXT NOT NULL)")
    database.connection.commit()
    holder = SQLiteDatabase(str(path), timeout=0)
    holder.connection.execute("BEGIN IMMEDIATE")
    try:
        status, _, _ = _request(_app(path), method="PUT", body={
            "schema_version": 1, "expected_version": 0, "profile_text": "candidate data",
        })
        assert status == "500 Internal Server Error"
    finally:
        holder.connection.rollback()
        holder.close()
        database.close()
    assert _request(_app(path))[2]["version"] == 0


def test_profile_get_from_existing_database_is_read_only(tmp_path):
    path = tmp_path / "profiles.sqlite"
    database = SQLiteDatabase(str(path))
    database.close()
    before = path.read_bytes()
    assert _request(_app(path))[2]["version"] == 0
    assert path.read_bytes() == before


def test_profile_put_rejects_oversized_content_length_header_before_reading(tmp_path):
    app = _app(tmp_path / "profiles.sqlite")
    environ = {
        "PATH_INFO": "/v1/candidate/profile", "REQUEST_METHOD": "PUT",
        "QUERY_STRING": "", "HTTP_AUTHORIZATION": "Bearer candidate-token",
        "CONTENT_TYPE": "application/json", "CONTENT_LENGTH": "9999999",
        "wsgi.input": BytesIO(b"{}"),
    }
    captured = {}
    def start_response(status, headers):
        captured["status"] = status
    body = b"".join(app(environ, start_response))
    assert json.loads(body) == {"error": "invalid_request"}
    assert captured["status"] == "400 Bad Request"
