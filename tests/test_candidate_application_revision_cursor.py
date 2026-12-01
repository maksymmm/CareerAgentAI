from __future__ import annotations

import base64
import hashlib
import json
import sqlite3
from io import BytesIO
from threading import Thread
from urllib.parse import urlencode
from wsgiref.simple_server import WSGIRequestHandler, make_server

import pytest

from career_agent_ai.application.career.candidate_application_cursor import (
    CandidateApplicationCursorStaleError,
    InvalidCandidateApplicationCursorError,
    MAX_SQLITE_INTEGER,
    decode_candidate_application_cursor,
    encode_candidate_application_cursor,
)
from career_agent_ai.application.jobs.job_application import JobApplication
from career_agent_ai.application.jobs.job_application_status import JobApplicationStatus
from career_agent_ai.application.runtime.composition import RuntimeCandidateApp
from career_agent_ai.application.storage.sqlite_candidate_applications import (
    SQLiteCandidateApplications,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_job_application_repository import (
    SQLiteJobApplicationRepository,
)


def _seed(path, applications):
    database = SQLiteDatabase(str(path))
    repository = SQLiteJobApplicationRepository(database)
    for application_id, owner in applications:
        application = JobApplication(
            application_id=application_id,
            user_id=owner,
            job_id="job-" + application_id,
            status=JobApplicationStatus.SAVED,
        )
        repository.add(application.transition(JobApplicationStatus.APPLIED, note="synthetic"))
    database.close()


def _update_status(path, application_id, status):
    database = SQLiteDatabase(str(path))
    repository = SQLiteJobApplicationRepository(database)
    current = repository.get(application_id)
    updated = current.transition(status, note="synthetic update")
    repository.update(updated, expected_version=current.version)
    database.close()


def _request(app, *, path="/v1/candidate/applications", query="", token="valid"):
    environ = {
        "REQUEST_METHOD": "GET",
        "PATH_INFO": path,
        "QUERY_STRING": query,
        "CONTENT_LENGTH": "0",
        "wsgi.input": BytesIO(b""),
    }
    if token is not None:
        environ["HTTP_AUTHORIZATION"] = "Bearer " + token
    captured = []
    body = b"".join(app(environ, lambda status, headers: captured.append((status, headers))))
    status, headers = captured[0]
    return status, dict(headers), json.loads(body)


def test_application_cursor_rejects_foreign_owner_and_noncanonical_payload(tmp_path):
    path = tmp_path / "application-cursor-owner.sqlite"
    _seed(path, [("app-1", "candidate-1"), ("app-2", "candidate-1")])
    baseline = path.read_bytes()
    page = SQLiteCandidateApplications(str(path)).list_page(user_id="candidate-1", limit=1)
    cursor = page["next_after"]
    assert decode_candidate_application_cursor(cursor, "candidate-1") == (2, "app-1")
    assert path.read_bytes() == baseline
    with pytest.raises(InvalidCandidateApplicationCursorError):
        SQLiteCandidateApplications(str(path)).list_page(
            user_id="candidate-2", limit=1, after=cursor
        )
    with pytest.raises(InvalidCandidateApplicationCursorError):
        decode_candidate_application_cursor(cursor + "=", "candidate-1")




def test_application_cursor_rejects_overflow_invalid_base64_and_invalid_identifiers():
    owner = "candidate-1"
    digest = hashlib.sha256(owner.encode("utf-8")).hexdigest()
    valid_id = base64.urlsafe_b64encode(b"app-1").decode("ascii").rstrip("=")
    with pytest.raises(InvalidCandidateApplicationCursorError):
        decode_candidate_application_cursor(
            f"v1.{digest}.9223372036854775808.{valid_id}", owner
        )
    with pytest.raises(InvalidCandidateApplicationCursorError):
        decode_candidate_application_cursor(f"v1.{digest}.1.A", owner)
    invalid_utf8 = base64.urlsafe_b64encode(bytes([0xFF])).decode("ascii").rstrip("=")
    with pytest.raises(InvalidCandidateApplicationCursorError):
        decode_candidate_application_cursor(f"v1.{digest}.1.{invalid_utf8}", owner)
    with pytest.raises(ValueError):
        encode_candidate_application_cursor(owner, True, "app-1")
    with pytest.raises(ValueError):
        encode_candidate_application_cursor(owner, 1, chr(0xD800))


def test_empty_owner_application_page_is_read_only_without_revision_row(tmp_path):
    path = tmp_path / "application-cursor-empty-owner.sqlite"
    _seed(path, [("app-1", "candidate-1")])
    baseline = path.read_bytes()
    page = SQLiteCandidateApplications(str(path)).list_page(user_id="candidate-2")
    assert page == {"schema_version": 1, "items": [], "next_after": None}
    assert path.read_bytes() == baseline


def test_missing_revision_for_existing_owner_fails_closed(tmp_path):
    path = tmp_path / "application-cursor-missing-revision.sqlite"
    _seed(path, [("app-1", "candidate-1")])
    database = SQLiteDatabase(str(path))
    database.connection.execute(
        "DELETE FROM candidate_application_list_revisions WHERE user_id = ?",
        ("candidate-1",),
    )
    database.connection.commit()
    database.close()
    with pytest.raises(ValueError, match="revision is missing"):
        SQLiteCandidateApplications(str(path)).list_page(user_id="candidate-1")


def test_application_cursor_fails_closed_when_filtered_collection_changes(tmp_path):
    path = tmp_path / "application-cursor-status.sqlite"
    _seed(path, [("app-1", "candidate-1"), ("app-2", "candidate-1"), ("foreign", "candidate-2")])
    projection = SQLiteCandidateApplications(str(path))
    first = projection.list_page(
        user_id="candidate-1", limit=1, status=JobApplicationStatus.APPLIED
    )
    assert first["items"][0]["application_id"] == "app-1"
    _update_status(path, "app-2", JobApplicationStatus.INTERVIEW)
    after_mutation = path.read_bytes()
    with pytest.raises(CandidateApplicationCursorStaleError):
        projection.list_page(
            user_id="candidate-1", limit=1, after=first["next_after"],
            status=JobApplicationStatus.APPLIED,
        )
    assert path.read_bytes() == after_mutation


def test_foreign_application_mutation_does_not_invalidate_owner_cursor(tmp_path):
    path = tmp_path / "application-cursor-foreign.sqlite"
    _seed(path, [("app-1", "candidate-1"), ("app-2", "candidate-1"), ("foreign", "candidate-2")])
    projection = SQLiteCandidateApplications(str(path))
    first = projection.list_page(user_id="candidate-1", limit=1)

    _update_status(path, "foreign", JobApplicationStatus.INTERVIEW)
    after_mutation = path.read_bytes()

    second = projection.list_page(
        user_id="candidate-1", limit=1, after=first["next_after"]
    )
    assert [item["application_id"] for item in second["items"]] == ["app-2"]
    assert second["next_after"] is None
    assert path.read_bytes() == after_mutation


def test_owner_transfer_invalidates_both_owner_cursors(tmp_path):
    path = tmp_path / "application-cursor-owner-transfer.sqlite"
    _seed(path, [
        ("a-1", "candidate-1"), ("a-2", "candidate-1"),
        ("b-1", "candidate-2"), ("b-2", "candidate-2"),
    ])
    projection = SQLiteCandidateApplications(str(path))
    owner_one = projection.list_page(user_id="candidate-1", limit=1)
    owner_two = projection.list_page(user_id="candidate-2", limit=1)

    database = SQLiteDatabase(str(path))
    database.connection.execute(
        "UPDATE job_applications SET user_id = ? WHERE application_id = ?",
        ("candidate-2", "a-2"),
    )
    database.connection.commit()
    database.close()

    with pytest.raises(CandidateApplicationCursorStaleError):
        projection.list_page(user_id="candidate-1", limit=1, after=owner_one["next_after"])
    with pytest.raises(CandidateApplicationCursorStaleError):
        projection.list_page(user_id="candidate-2", limit=1, after=owner_two["next_after"])


@pytest.mark.parametrize("mutation", ["insert", "delete"])
def test_application_insert_and_delete_invalidate_collection_cursor(tmp_path, mutation):
    path = tmp_path / f"application-cursor-{mutation}.sqlite"
    _seed(path, [("app-1", "candidate-1"), ("app-2", "candidate-1")])
    projection = SQLiteCandidateApplications(str(path))
    first = projection.list_page(user_id="candidate-1", limit=1)

    database = SQLiteDatabase(str(path))
    repository = SQLiteJobApplicationRepository(database)
    if mutation == "insert":
        application = JobApplication(
            application_id="app-0", user_id="candidate-1", job_id="job-app-0",
            status=JobApplicationStatus.SAVED,
        )
        repository.add(application.transition(JobApplicationStatus.APPLIED, note="synthetic"))
    else:
        database.connection.execute(
            "DELETE FROM job_applications WHERE application_id = ?", ("app-2",)
        )
        database.connection.commit()
    database.close()

    with pytest.raises(CandidateApplicationCursorStaleError):
        projection.list_page(user_id="candidate-1", limit=1, after=first["next_after"])




def test_existing_application_database_seeds_revision_metadata_on_repository_upgrade(tmp_path):
    path = tmp_path / "application-cursor-legacy.sqlite"
    _seed(path, [("app-1", "candidate-1"), ("app-2", "candidate-1")])

    database = SQLiteDatabase(str(path))
    for trigger in (
        "candidate_application_list_revision_insert",
        "candidate_application_list_revision_update",
        "candidate_application_list_revision_delete",
    ):
        database.connection.execute(f"DROP TRIGGER {trigger}")
    database.connection.execute("DROP TABLE candidate_application_list_revisions")
    database.connection.commit()
    database.close()

    database = SQLiteDatabase(str(path))
    SQLiteJobApplicationRepository(database)
    revision = database.connection.execute(
        "SELECT revision FROM candidate_application_list_revisions WHERE user_id = ?",
        ("candidate-1",),
    ).fetchone()[0]
    assert revision == 1
    database.close()

    page = SQLiteCandidateApplications(str(path)).list_page(user_id="candidate-1", limit=1)
    assert decode_candidate_application_cursor(page["next_after"], "candidate-1") == (1, "app-1")


def test_application_revision_overflow_rejects_aggregate_update_atomically(tmp_path):
    path = tmp_path / "application-cursor-overflow.sqlite"
    _seed(path, [("app-1", "candidate-1")])
    database = SQLiteDatabase(str(path))
    repository = SQLiteJobApplicationRepository(database)
    database.connection.execute(
        "UPDATE candidate_application_list_revisions SET revision = ? WHERE user_id = ?",
        (MAX_SQLITE_INTEGER, "candidate-1"),
    )
    database.connection.commit()
    current = repository.get("app-1")
    with pytest.raises(sqlite3.IntegrityError):
        repository.update(
            current.transition(JobApplicationStatus.INTERVIEW, note="synthetic"),
            expected_version=current.version,
        )
    persisted = repository.get("app-1")
    revision = database.connection.execute(
        "SELECT revision FROM candidate_application_list_revisions WHERE user_id = ?",
        ("candidate-1",),
    ).fetchone()[0]
    assert persisted.status is JobApplicationStatus.APPLIED
    assert persisted.version == current.version
    assert revision == MAX_SQLITE_INTEGER
    database.close()


def test_candidate_http_returns_409_for_stale_application_cursor(tmp_path):
    path = tmp_path / "application-cursor-http.sqlite"
    _seed(path, [("app-1", "candidate-1"), ("app-2", "candidate-1")])
    runtime = RuntimeCandidateApp(
        database_path=str(path), jobs=(),
        resolve_bearer=lambda token: "candidate-1" if token == "valid" else None,
    )
    try:
        status, headers, first = _request(runtime, query="limit=1")
        assert status == "200 OK"
        assert headers["Cache-Control"] == "no-store"
        cursor = first["next_after"]
        assert len(cursor) <= 1200
        _update_status(path, "app-2", JobApplicationStatus.INTERVIEW)
        status, stale_headers, stale = _request(runtime, query=urlencode({"limit": 1, "after": cursor}))
        assert status == "409 Conflict"
        assert stale_headers["Cache-Control"] == "no-store"
        assert stale == {"error": "application_cursor_stale"}
        status, _, refreshed = _request(runtime, query="limit=1")
        assert status == "200 OK"
        assert refreshed["items"][0]["application_id"] == "app-1"
        from career_agent_ai.application.api import candidate_approval_openapi_document
        contract = candidate_approval_openapi_document()["paths"]["/v1/candidate/applications"]["get"]
        assert "409" in contract["responses"]
        after_schema = next(
            parameter["schema"] for parameter in contract["parameters"]
            if parameter["name"] == "after"
        )
        assert after_schema["maxLength"] == 1200
        assert contract["responses"]["200"]["content"]["application/json"]["schema"]["properties"]["next_after"]["maxLength"] == 1200
    finally:
        runtime.close()


def test_candidate_application_browser_reloads_after_stale_collection_cursor(tmp_path):
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    from playwright.sync_api import expect

    path = tmp_path / "application-cursor-browser.sqlite"
    _seed(path, [(f"app-{index:03d}", "candidate-1") for index in range(1, 27)])
    runtime = RuntimeCandidateApp(
        database_path=str(path), jobs=(),
        resolve_bearer=lambda token: "candidate-1" if token == "valid" else None,
    )

    class QuietHandler(WSGIRequestHandler):
        def log_message(self, format, *args):
            pass

    server = make_server("127.0.0.1", 0, runtime, handler_class=QuietHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.goto(f"http://127.0.0.1:{server.server_port}/sandbox/candidate")
                page.locator("#token").fill("valid")
                page.get_by_role("button", name="Load my applications").click()
                expect(page.locator("#owned-applications li")).to_have_count(25)
                expect(page.locator("#next-applications")).to_be_enabled()

                database = SQLiteDatabase(str(path))
                repository = SQLiteJobApplicationRepository(database)
                new_application = JobApplication(
                    application_id="app-000", user_id="candidate-1", job_id="job-app-000",
                    status=JobApplicationStatus.SAVED,
                )
                repository.add(new_application.transition(
                    JobApplicationStatus.APPLIED, note="concurrent synthetic insert"
                ))
                database.close()

                page.locator("#next-applications").click()
                expect(page.locator("#owned-applications")).to_be_empty()
                expect(page.locator("#applications-state")).to_contain_text(
                    "The application list changed while paging."
                )
                expect(page.locator("#next-applications")).to_be_disabled()

                page.get_by_role("button", name="Load my applications").click()
                expect(page.locator("#owned-applications li")).to_have_count(25)
                expect(page.locator("#owned-applications")).to_contain_text("app-000")
                expect(page.locator("#next-applications")).to_be_enabled()
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        runtime.close()



def test_ci_keeps_independent_two_decimal_coverage_gate():
    from pathlib import Path

    workflow = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    pytest_step = workflow.index("- name: Run test suite")
    coverage_step = workflow.index("- name: Run independent coverage threshold")
    release_job = workflow.index("  release-evidence:")
    assert pytest_step < coverage_step < release_job
    assert "if: always() && !cancelled()" in workflow[coverage_step:release_job]
    assert "python -m coverage report --precision=2 --fail-under=90" in workflow[coverage_step:release_job]
