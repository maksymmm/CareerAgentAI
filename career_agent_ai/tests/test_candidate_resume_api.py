from __future__ import annotations

from io import BytesIO
import json

import pytest

from career_agent_ai.application.api.candidate_resume_api import (
    CandidateResumeWSGIApp,
    candidate_resume_openapi_document,
)
from career_agent_ai.application.storage.sqlite_candidate_resumes import (
    CandidateResumeConflictError,
    CandidateResumeNotFoundError,
    SQLiteCandidateResumeRepository,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase


class _Delegate:
    def __call__(self, environ, start_response):
        start_response("204 No Content", [("Content-Length", "0")])
        return [b""]


def _app(path):
    return CandidateResumeWSGIApp(
        _Delegate(), database_path=str(path),
        resolve_bearer=lambda token: {
            "candidate-token": "candidate-1",
            "other-token": "candidate-2",
        }.get(token),
    )


def _request(app, *, method="GET", path="/v1/candidate/resumes", body=None,
             token="candidate-token", query=""):
    raw = b"" if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    environ = {
        "PATH_INFO": path, "REQUEST_METHOD": method, "QUERY_STRING": query,
        "HTTP_AUTHORIZATION": f"Bearer {token}" if token else "",
        "CONTENT_TYPE": "application/json", "CONTENT_LENGTH": str(len(raw)),
        "wsgi.input": BytesIO(raw),
    }
    captured = {}
    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = dict(headers)
    result = b"".join(app(environ, start_response))
    return captured["status"], captured["headers"], json.loads(result) if result else None


def _create(app, title="Backend engineer", text="Python\nSQLite"):
    return _request(app, method="POST", body={
        "schema_version": 1, "title": title, "resume_text": text,
    })


def test_resume_list_is_empty_and_does_not_create_database(tmp_path):
    path = tmp_path / "missing.sqlite"
    status, headers, body = _request(_app(path))
    assert status == "200 OK"
    assert body == {"schema_version": 1, "items": [], "truncated": False}
    assert headers["Cache-Control"] == "no-store"
    assert not path.exists()


def test_resume_create_get_update_and_archive_round_trip(tmp_path):
    app = _app(tmp_path / "resumes.sqlite")
    status, _, created = _create(app)
    assert status == "201 Created"
    assert created["title"] == "Backend engineer"
    assert created["resume_text"] == "Python\nSQLite"
    assert created["version"] == 1
    resume_path = f"/v1/candidate/resumes/{created['resume_id']}"
    assert _request(app, path=resume_path)[2] == created
    listed = _request(app)[2]
    assert listed["items"][0]["resume_id"] == created["resume_id"]
    status, _, updated = _request(app, method="PUT", path=resume_path, body={
        "schema_version": 1, "expected_version": 1,
        "title": "Senior backend engineer", "resume_text": "Python\nPostgreSQL",
    })
    assert status == "200 OK"
    assert updated["version"] == 2
    assert updated["title"] == "Senior backend engineer"
    status, _, archived = _request(app, method="DELETE", path=resume_path, body={
        "schema_version": 1, "expected_version": 2,
    })
    assert status == "200 OK"
    assert archived == {"schema_version": 1, "archived": True}
    assert _request(app)[2]["items"] == []
    assert _request(app, path=resume_path)[0] == "404 Not Found"


def test_resume_records_are_isolated_by_authenticated_owner(tmp_path):
    app = _app(tmp_path / "resumes.sqlite")
    _, _, created = _create(app)
    path = f"/v1/candidate/resumes/{created['resume_id']}"
    assert _request(app, path=path, token="other-token")[0] == "404 Not Found"
    assert _request(app, token="other-token")[2]["items"] == []
    assert _request(app, token="invalid-token")[0] == "401 Unauthorized"


def test_stale_resume_update_and_archive_conflict_without_mutation(tmp_path):
    app = _app(tmp_path / "resumes.sqlite")
    _, _, created = _create(app)
    path = f"/v1/candidate/resumes/{created['resume_id']}"
    stale = _request(app, method="PUT", path=path, body={
        "schema_version": 1, "expected_version": 0,
        "title": "Stale", "resume_text": "Stale content",
    })
    assert stale[0] == "409 Conflict"
    assert _request(app, method="DELETE", path=path, body={
        "schema_version": 1, "expected_version": 0,
    })[0] == "409 Conflict"
    assert _request(app, path=path)[2]["version"] == 1


@pytest.mark.parametrize("body", [
    {"schema_version": 2, "title": "Valid", "resume_text": "Valid"},
    {"schema_version": 1, "title": "", "resume_text": "Valid"},
    {"schema_version": 1, "title": "Valid", "resume_text": ""},
    {"schema_version": 1, "title": "Valid", "resume_text": "x" * 50001},
    {"schema_version": 1, "title": "Valid", "resume_text": "bad\x00text"},
    {"schema_version": 1, "title": "Valid", "resume_text": "Valid", "user_id": "victim"},
])
def test_invalid_resume_create_is_rejected_without_writing(tmp_path, body):
    app = _app(tmp_path / "resumes.sqlite")
    assert _request(app, method="POST", body=body)[0] == "400 Bad Request"
    assert _request(app)[2]["items"] == []


def test_resume_route_rejects_bad_method_query_and_identifier(tmp_path):
    app = _app(tmp_path / "resumes.sqlite")
    assert _request(app, method="PATCH")[0] == "405 Method Not Allowed"
    assert _request(app, query="unexpected=1")[0] == "400 Bad Request"
    assert _request(app, path="/v1/candidate/resumes/not-an-id")[0] == "204 No Content"


def test_resume_write_requires_json_and_rejects_duplicate_members(tmp_path):
    app = _app(tmp_path / "resumes.sqlite")
    raw = b'{"schema_version":1,"title":"safe","title":"overwritten","resume_text":"Python"}'
    environ = {
        "PATH_INFO": "/v1/candidate/resumes", "REQUEST_METHOD": "POST",
        "QUERY_STRING": "", "HTTP_AUTHORIZATION": "Bearer candidate-token",
        "CONTENT_TYPE": "application/json", "CONTENT_LENGTH": str(len(raw)),
        "wsgi.input": BytesIO(raw),
    }
    captured = {}
    def start_response(status, headers):
        captured["status"] = status
    body = b"".join(app(environ, start_response))
    assert json.loads(body) == {"error": "invalid_request"}
    assert captured["status"] == "400 Bad Request"
    assert _request(app, method="POST", body={
        "schema_version": 1, "title": "valid", "resume_text": "text",
    })[0] == "201 Created"
    raw = b'{"schema_version":1,"expected_version":1}'
    environ.update({
        "PATH_INFO": "/v1/candidate/resumes/" + "a" * 32,
        "REQUEST_METHOD": "DELETE", "CONTENT_TYPE": "text/plain",
        "CONTENT_LENGTH": str(len(raw)), "wsgi.input": BytesIO(raw),
    })
    body = b"".join(app(environ, start_response))
    assert captured["status"] == "415 Unsupported Media Type"


def test_resume_repository_validates_text_title_and_version(tmp_path):
    repository = SQLiteCandidateResumeRepository(str(tmp_path / "resumes.sqlite"))
    with pytest.raises(ValueError):
        repository.validate_text("bad\ud800")
    with pytest.raises(TypeError):
        repository.validate_title(10)
    with pytest.raises(ValueError):
        repository.validate_version(True)
    with pytest.raises(ValueError):
        repository.validate_version(1 << 63)


def test_resume_storage_fails_closed_on_writer_contention(tmp_path):
    path = str(tmp_path / "resumes.sqlite")
    database = SQLiteDatabase(path)
    database.connection.execute(
        "CREATE TABLE candidate_resumes (resume_id TEXT PRIMARY KEY NOT NULL, "
        "user_id TEXT NOT NULL, title TEXT NOT NULL, resume_text TEXT NOT NULL, "
        "version INTEGER NOT NULL CHECK(version >= 1), created_at TEXT NOT NULL, "
        "updated_at TEXT NOT NULL, archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0, 1)))"
    )
    database.connection.commit()
    holder = SQLiteDatabase(path, timeout=0)
    holder.connection.execute("BEGIN IMMEDIATE")
    try:
        assert _create(_app(path))[0] == "500 Internal Server Error"
    finally:
        holder.connection.rollback()
        holder.close()
        database.close()
    assert _request(_app(path))[2]["items"] == []


def test_resume_openapi_documents_owner_auth_and_versioned_archive():
    document = candidate_resume_openapi_document()
    assert document["paths"]["/v1/candidate/resumes"]["get"]["security"] == [{"bearerAuth": []}]
    assert document["paths"]["/v1/candidate/resumes/{resume_id}"]["delete"]["operationId"] == "archiveCandidateResume"

def test_candidate_dashboard_exposes_resume_manager_and_run_profile_prefill():
    from career_agent_ai.application.api.candidate_sandbox_ui import candidate_sandbox_html

    html = candidate_sandbox_html().decode("utf-8")
    assert 'id="resume-manager"' in html
    assert 'id="resume-list"' in html
    assert 'id="resume-title"' in html
    assert 'id="resume-text"' in html
    assert 'id="resume-save"' in html
    assert 'id="resume-archive"' in html
    assert 'id="resume-use"' in html
    assert "/v1/candidate/resumes" in html
    assert "resumeContextGeneration" in html
    assert "Credentials changed. Load saved resumes again." in html
    assert "resumeVersion + 1" in html
