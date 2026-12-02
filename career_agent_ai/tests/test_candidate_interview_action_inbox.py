"""Owner-scoped, bounded candidate interview-action inbox regressions."""

from __future__ import annotations

from hashlib import sha256
from io import BytesIO
import json
import sqlite3

import pytest

from career_agent_ai.application.api.candidate_approval_api import (
    CandidateApprovalWSGIApp,
    candidate_approval_openapi_document,
)
from career_agent_ai.application.api.candidate_sandbox_ui import candidate_sandbox_html
from career_agent_ai.application.career.autonomous_loop_models import (
    CareerLoopPhase,
    CareerLoopRequest,
    CareerLoopState,
    HumanActionEvent,
    HumanActionKind,
)
from career_agent_ai.application.runtime.composition import RuntimeCandidateApp
from career_agent_ai.application.career.autonomous_loop_repository import (
    CandidateInterviewActionCursorStaleError,
    CareerLoopConflictError,
)
from career_agent_ai.application.storage.sqlite_career_loop_repository import (
    SQLiteCandidateRunStatusProjection,
    SQLiteCareerLoopRepository,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase


APPROVAL_DETAILS = {
    "event_id": "event-approval-1",
    "employer": "Sandbox GmbH",
    "event_type": "interview",
    "location": "",
    "local_date": "2026-12-08",
    "local_start_time": "10:00:00",
    "local_end_date": "2026-12-08",
    "local_end_time": "11:00:00",
    "timezone": "Europe/Berlin",
    "utc_offset": "+01:00",
    "end_utc_offset": "+01:00",
    "status": "proposed",
}
RECONCILIATION_DETAILS = {
    "operation_id": "run-reconcile-1:interview-accept",
    "event_id": "event-reconcile-1",
    "employer": "Sandbox GmbH",
    "local_date": "2026-12-08",
    "local_start_time": "10:00:00",
    "timezone": "Europe/Berlin",
    "instruction": "Verify the sandbox calendar outcome.",
}


def _save_state(
    repository: SQLiteCareerLoopRepository,
    *,
    run_id: str,
    owner: str,
    phase: CareerLoopPhase,
    kind: HumanActionKind,
    details: dict,
) -> None:
    state = CareerLoopState(
        run_id=run_id,
        request=CareerLoopRequest(
            user_id=owner,
            keyword="software engineer",
            candidate_profile="Synthetic candidate profile.",
        ),
        phase=phase,
        pending_human_action=HumanActionEvent(
            kind=kind,
            title="Review this interview action",
            details=details,
        ),
    )
    repository.save(state)


def _request(app, *, path="/v1/candidate/interview-actions", query="", token="owner-token", method="GET"):
    status_headers = []
    environ = {
        "PATH_INFO": path,
        "QUERY_STRING": query,
        "REQUEST_METHOD": method,
        "HTTP_AUTHORIZATION": "" if token is None else f"Bearer {token}",
        "CONTENT_LENGTH": "0",
        "wsgi.input": BytesIO(b""),
    }
    body = b"".join(app(environ, lambda status, headers: status_headers.append((status, headers))))
    return status_headers[0], json.loads(body)


def test_projection_lists_only_owned_interview_actions_in_bounded_keyset_pages(tmp_path):
    path = tmp_path / "candidate-inbox.sqlite"
    database = SQLiteDatabase(str(path))
    repository = SQLiteCareerLoopRepository(database)
    _save_state(
        repository, run_id="run-a", owner="candidate-1",
        phase=CareerLoopPhase.INTERVIEW_APPROVAL,
        kind=HumanActionKind.APPROVE_INTERVIEW, details=APPROVAL_DETAILS,
    )
    _save_state(
        repository, run_id="run-b", owner="candidate-2",
        phase=CareerLoopPhase.INTERVIEW_APPROVAL,
        kind=HumanActionKind.APPROVE_INTERVIEW, details=APPROVAL_DETAILS,
    )
    _save_state(
        repository, run_id="run-c", owner="candidate-1",
        phase=CareerLoopPhase.INTERVIEW_RECONCILIATION,
        kind=HumanActionKind.RECONCILE_INTERVIEW_RESPONSE,
        details=RECONCILIATION_DETAILS,
    )
    _save_state(
        repository, run_id="run-d", owner="candidate-1",
        phase=CareerLoopPhase.APPLICATION_APPROVAL,
        kind=HumanActionKind.APPROVE_APPLICATION, details={"job_id": "job-1"},
    )
    database.close()

    read_database = SQLiteDatabase.open_read_only(str(path))
    try:
        projection = SQLiteCandidateRunStatusProjection(read_database)
        first = projection.list_interview_actions(user_id="candidate-1", limit=1)
        second = projection.list_interview_actions(
            user_id="candidate-1", limit=1, after=first["next_after"],
            revision=first["revision"],
        )
    finally:
        read_database.close()

    assert first["schema_version"] == 1
    assert first["revision"] == second["revision"]
    assert first["revision"].isdigit()
    assert [item["run_id"] for item in first["items"]] == ["run-a"]
    assert first["next_after"] == "run-a"
    assert [item["run_id"] for item in second["items"]] == ["run-c"]
    assert second["next_after"] is None
    approval = first["items"][0]
    reconciliation = second["items"][0]
    assert approval["action_kind"] == "approve_interview"
    assert approval["state_version"] == 1
    assert approval["event_id"] == APPROVAL_DETAILS["event_id"]
    assert reconciliation["action_kind"] == "reconcile_interview_response"
    assert reconciliation["event_type"] is None
    assert reconciliation["location"] is None
    assert reconciliation["status"] is None
    assert "operation_id" not in reconciliation
    assert "provider_event_id" not in reconciliation
    assert "provider_event_id" not in approval


def test_projection_rejects_phase_action_mismatch_and_duplicate_json_members(tmp_path):
    path = tmp_path / "candidate-inbox-corrupt.sqlite"
    database = SQLiteDatabase(str(path))
    repository = SQLiteCareerLoopRepository(database)
    _save_state(
        repository, run_id="run-mismatch", owner="candidate-1",
        phase=CareerLoopPhase.INTERVIEW_APPROVAL,
        kind=HumanActionKind.RECONCILE_INTERVIEW_RESPONSE,
        details=RECONCILIATION_DETAILS,
    )
    database.close()

    read_database = SQLiteDatabase.open_read_only(str(path))
    try:
        with pytest.raises(ValueError, match="Persisted interview action is malformed"):
            SQLiteCandidateRunStatusProjection(read_database).list_interview_actions(
                user_id="candidate-1"
            )
    finally:
        read_database.close()

    database = SQLiteDatabase(str(path))
    raw_payload = database.connection.execute(
        "SELECT payload_json FROM autonomous_career_loops WHERE run_id = ?",
        ("run-mismatch",),
    ).fetchone()[0]
    malformed_payload = raw_payload.replace(
        '"phase":"interview_approval"',
        '"phase":"interview_reconciliation"',
    ).replace(
        '"kind":"reconcile_interview_response"',
        '"kind":"approve_interview","kind":"reconcile_interview_response"',
    )
    database.connection.execute(
        "UPDATE autonomous_career_loops SET phase = ?, payload_json = ? WHERE run_id = ?",
        (CareerLoopPhase.INTERVIEW_RECONCILIATION.value, malformed_payload, "run-mismatch"),
    )
    database.connection.commit()
    database.close()

    read_database = SQLiteDatabase.open_read_only(str(path))
    try:
        with pytest.raises(ValueError, match="Persisted interview action is malformed"):
            SQLiteCandidateRunStatusProjection(read_database).list_interview_actions(
                user_id="candidate-1"
            )
    finally:
        read_database.close()


def test_candidate_http_inbox_authenticates_owner_and_rejects_unbounded_query():
    class Inbox:
        def __init__(self):
            self.calls = []

        def list_interview_actions(self, **kwargs):
            self.calls.append(kwargs)
            return {"schema_version": 1, "revision": "0", "items": [], "next_after": None}

    inbox = Inbox()
    app = CandidateApprovalWSGIApp(
        inbox,
        resolve_bearer=lambda token: "candidate-1" if token == "owner-token" else None,
    )
    (status, headers), body = _request(app, query="limit=2&after=run-1&revision=0")
    assert status == "200 OK"
    assert ("Cache-Control", "no-store") in headers
    assert body == {"schema_version": 1, "revision": "0", "items": [], "next_after": None}
    assert inbox.calls == [{
        "user_id": "candidate-1", "limit": 2, "after": "run-1", "revision": "0"
    }]

    for query in (
        "limit=0", "limit=101", "limit=2&limit=3", "phase=interview_approval",
        "owner=candidate-2", "after=", "limit=true", "after=run-1", "revision=0",
        "after=run-1&revision=00", "after=run-1&revision=9223372036854775808",
    ):
        (bad_status, _), _ = _request(app, query=query)
        assert bad_status == "400 Bad Request"
    assert inbox.calls == [{
        "user_id": "candidate-1", "limit": 2, "after": "run-1", "revision": "0"
    }]
    assert _request(app, token=None)[0][0] == "401 Unauthorized"
    assert _request(app, method="POST")[0][0] == "405 Method Not Allowed"


def test_runtime_inbox_is_read_only_after_restart_and_returns_version(tmp_path):
    path = tmp_path / "runtime-inbox.sqlite"
    database = SQLiteDatabase(str(path))
    repository = SQLiteCareerLoopRepository(database)
    _save_state(
        repository, run_id="run-runtime", owner="candidate-1",
        phase=CareerLoopPhase.INTERVIEW_APPROVAL,
        kind=HumanActionKind.APPROVE_INTERVIEW, details=APPROVAL_DETAILS,
    )
    database.close()

    before = sha256(path.read_bytes()).hexdigest()
    runtime = RuntimeCandidateApp(
        database_path=str(path), jobs=(),
        resolve_bearer=lambda token: "candidate-1" if token == "owner-token" else None,
    )
    page = runtime.list_interview_actions(user_id="candidate-1")
    after = sha256(path.read_bytes()).hexdigest()
    runtime.close()

    assert page["items"][0]["run_id"] == "run-runtime"
    assert page["items"][0]["state_version"] == 1
    assert page["revision"] == "1"
    assert before == after


def test_candidate_ui_publishes_the_read_only_interview_inbox_contract():
    html = candidate_sandbox_html().decode("utf-8")
    assert 'id="interview-actions-title"' in html
    assert 'id="load-interview-actions"' in html
    assert 'id="interview-actions"' in html
    assert 'id="next-interview-actions"' in html
    assert "/v1/candidate/interview-actions?limit=25" in html
    assert "selectRun(item.run_id, item.state_version)" in html
    assert "provider or operation identifiers" in html
    assert "&revision=" in html


def test_openapi_publishes_strict_interview_action_inbox_without_private_identifiers():
    operation = candidate_approval_openapi_document()["paths"][
        "/v1/candidate/interview-actions"
    ]["get"]
    assert operation["operationId"] == "listCandidateInterviewActions"
    assert operation["security"] == [{"bearerAuth": []}]
    assert operation["responses"]["200"]["headers"]["Cache-Control"]["schema"] == {
        "const": "no-store"
    }
    parameters = {item["name"]: item for item in operation["parameters"]}
    assert set(parameters) == {"limit", "after", "revision"}
    assert parameters["revision"]["schema"]["pattern"] == "^(0|[1-9][0-9]{0,18})$"
    response_schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
    assert "revision" in response_schema["required"]
    assert "409" in operation["responses"]
    item = operation["responses"]["200"]["content"]["application/json"]["schema"][
        "properties"
    ]["items"]["items"]
    assert item["additionalProperties"] is False
    assert "operation_id" not in item["properties"]
    assert "provider_event_id" not in item["properties"]


def test_candidate_browser_loads_and_selects_an_owner_scoped_interview_action():
    pytest.importorskip("playwright.sync_api")
    from threading import Thread
    from wsgiref.simple_server import make_server

    from playwright.sync_api import sync_playwright

    items = [
        {
            "run_id": "run-browser-approval",
            "state_version": 7,
            "phase": "interview_approval",
            "action_kind": "approve_interview",
            "title": "Approve interview/trial-day calendar response",
            "event_id": "event-browser-approval",
            "employer": "Sandbox GmbH",
            "event_type": "interview",
            "location": "Sandbox video room",
            "local_date": "2026-12-08",
            "local_start_time": "10:00:00",
            "timezone": "Europe/Berlin",
            "status": "proposed",
        },
        {
            "run_id": "run-browser-reconcile",
            "state_version": 9,
            "phase": "interview_reconciliation",
            "action_kind": "reconcile_interview_response",
            "title": "Reconcile ambiguous interview/calendar response",
            "event_id": "event-browser-reconcile",
            "employer": "Sandbox GmbH",
            "event_type": None,
            "location": None,
            "local_date": "2026-12-08",
            "local_start_time": "10:00:00",
            "timezone": "Europe/Berlin",
            "status": None,
        },
    ]

    def wsgi(environ, start_response):
        path = environ.get("PATH_INFO")
        if path == "/sandbox/candidate":
            body = candidate_sandbox_html()
            start_response("200 OK", [("Content-Type", "text/html; charset=utf-8")])
            return [body]
        if path == "/v1/candidate/interview-actions":
            assert environ.get("HTTP_AUTHORIZATION") == "Bearer owner-token"
            body = json.dumps({
                "schema_version": 1, "revision": "7", "items": items, "next_after": None,
            }).encode()
            start_response("200 OK", [
                ("Content-Type", "application/json"),
                ("Cache-Control", "no-store"),
            ])
            return [body]
        start_response("404 Not Found", [("Content-Type", "application/json")])
        return [b'{"error":"not_found"}']

    server = make_server("127.0.0.1", 0, wsgi)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/sandbox/candidate")
            page.fill("#token", "owner-token")
            page.click("#load-interview-actions")
            page.wait_for_selector("#interview-actions li button")
            assert "Sandbox GmbH" in page.locator("#interview-actions").text_content()
            assert "operation_id" not in page.locator("#interview-actions").text_content()
            buttons = page.locator("#interview-actions li button")
            assert buttons.count() == 2
            buttons.nth(0).click()
            assert page.locator("#run-id").input_value() == "run-browser-approval"
            assert "Load its current approval prompt" in page.locator("#result").text_content()
            buttons.nth(1).click()
            assert page.locator("#run-id").input_value() == "run-browser-reconcile"
            assert "Refresh run status" in page.locator("#result").text_content()
            browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


def test_projection_uses_two_indexed_phase_ranges_with_a_bounded_limit(tmp_path):
    path = tmp_path / "candidate-inbox-index.sqlite"
    database = SQLiteDatabase(str(path))
    repository = SQLiteCareerLoopRepository(database)
    _save_state(
        repository, run_id="run-approval", owner="candidate-1",
        phase=CareerLoopPhase.INTERVIEW_APPROVAL,
        kind=HumanActionKind.APPROVE_INTERVIEW, details=APPROVAL_DETAILS,
    )
    _save_state(
        repository, run_id="run-reconcile", owner="candidate-1",
        phase=CareerLoopPhase.INTERVIEW_RECONCILIATION,
        kind=HumanActionKind.RECONCILE_INTERVIEW_RESPONSE,
        details=RECONCILIATION_DETAILS,
    )

    plan = database.connection.execute(
        """
        EXPLAIN QUERY PLAN
        WITH approval_rows AS (
            SELECT run_id, owner_user_id, payload_json, version, phase
            FROM autonomous_career_loops
            WHERE owner_user_id = ? AND phase = ? AND run_id > ?
            ORDER BY run_id LIMIT ?
        ),
        reconciliation_rows AS (
            SELECT run_id, owner_user_id, payload_json, version, phase
            FROM autonomous_career_loops
            WHERE owner_user_id = ? AND phase = ? AND run_id > ?
            ORDER BY run_id LIMIT ?
        ),
        bounded_rows AS (
            SELECT * FROM approval_rows
            UNION ALL
            SELECT * FROM reconciliation_rows
        )
        SELECT * FROM bounded_rows ORDER BY run_id LIMIT ?
        """,
        (
            "candidate-1", CareerLoopPhase.INTERVIEW_APPROVAL.value, "", 3,
            "candidate-1", CareerLoopPhase.INTERVIEW_RECONCILIATION.value, "", 3, 3,
        ),
    ).fetchall()
    assert sum("idx_autonomous_loop_owner_phase" in row[3] for row in plan) >= 2

    statements = []
    database.connection.set_trace_callback(statements.append)
    page = SQLiteCandidateRunStatusProjection(database).list_interview_actions(
        user_id="candidate-1", limit=2
    )
    database.connection.set_trace_callback(None)
    selects = [statement for statement in statements if statement.lstrip().startswith("WITH approval_rows")]
    database.close()

    assert len(selects) == 1
    assert selects[0].count("LIMIT 3") == 3
    assert "phase IN" not in selects[0]
    assert [item["run_id"] for item in page["items"]] == ["run-approval", "run-reconcile"]


def test_interview_action_revision_invalidates_continuation_after_run_update(tmp_path):
    path = tmp_path / "candidate-inbox-revision.sqlite"
    database = SQLiteDatabase(str(path))
    repository = SQLiteCareerLoopRepository(database)
    _save_state(repository, run_id="run-a", owner="candidate-1",
                phase=CareerLoopPhase.INTERVIEW_APPROVAL,
                kind=HumanActionKind.APPROVE_INTERVIEW, details=APPROVAL_DETAILS)
    _save_state(repository, run_id="run-b", owner="candidate-1",
                phase=CareerLoopPhase.INTERVIEW_RECONCILIATION,
                kind=HumanActionKind.RECONCILE_INTERVIEW_RESPONSE,
                details=RECONCILIATION_DETAILS)
    projection = SQLiteCandidateRunStatusProjection(database)
    first = projection.list_interview_actions(user_id="candidate-1", limit=1)
    assert first["next_after"] == "run-a"
    repository.save(repository.get("run-b"))
    with pytest.raises(CandidateInterviewActionCursorStaleError):
        projection.list_interview_actions(
            user_id="candidate-1", limit=1,
            after=first["next_after"], revision=first["revision"],
        )
    refreshed = projection.list_interview_actions(user_id="candidate-1", limit=1)
    assert int(refreshed["revision"]) > int(first["revision"])
    database.close()


def test_interview_action_revision_tracks_owner_transfer_and_phase_removal(tmp_path):
    path = tmp_path / "candidate-inbox-owner-transfer.sqlite"
    database = SQLiteDatabase(str(path))
    repository = SQLiteCareerLoopRepository(database)
    _save_state(repository, run_id="run-transfer", owner="candidate-1",
                phase=CareerLoopPhase.INTERVIEW_APPROVAL,
                kind=HumanActionKind.APPROVE_INTERVIEW, details=APPROVAL_DETAILS)
    connection = database.connection
    connection.execute(
        "UPDATE autonomous_career_loops SET owner_user_id = ? WHERE run_id = ?",
        ("candidate-2", "run-transfer"),
    )
    connection.commit()
    revisions = dict(connection.execute(
        "SELECT candidate_id, revision FROM candidate_interview_action_revisions"
    ).fetchall())
    assert revisions == {"candidate-1": 2, "candidate-2": 1}
    connection.execute(
        "UPDATE autonomous_career_loops SET phase = ? WHERE run_id = ?",
        (CareerLoopPhase.COMPLETE.value, "run-transfer"),
    )
    connection.commit()
    assert connection.execute(
        "SELECT revision FROM candidate_interview_action_revisions WHERE candidate_id = ?",
        ("candidate-2",),
    ).fetchone()[0] == 2
    database.close()


def test_interview_action_revision_overflow_aborts_candidate_state_update(tmp_path):
    path = tmp_path / "candidate-inbox-revision-overflow.sqlite"
    database = SQLiteDatabase(str(path))
    repository = SQLiteCareerLoopRepository(database)
    _save_state(repository, run_id="run-overflow", owner="candidate-1",
                phase=CareerLoopPhase.INTERVIEW_APPROVAL,
                kind=HumanActionKind.APPROVE_INTERVIEW, details=APPROVAL_DETAILS)
    database.connection.execute(
        "UPDATE candidate_interview_action_revisions SET revision = ? WHERE candidate_id = ?",
        ((1 << 63) - 1, "candidate-1"),
    )
    database.connection.commit()
    state = repository.get("run-overflow")
    with pytest.raises(CareerLoopConflictError):
        repository.save(state)
    assert state.version == 1
    assert database.connection.execute(
        "SELECT version FROM autonomous_career_loops WHERE run_id = ?",
        ("run-overflow",),
    ).fetchone()[0] == 1
    assert database.connection.execute(
        "SELECT revision FROM candidate_interview_action_revisions WHERE candidate_id = ?",
        ("candidate-1",),
    ).fetchone()[0] == (1 << 63) - 1
    database.close()


def test_interview_action_revision_backfill_is_writable_only(tmp_path):
    path = tmp_path / "candidate-inbox-revision-backfill.sqlite"
    database = SQLiteDatabase(str(path))
    repository = SQLiteCareerLoopRepository(database)
    _save_state(repository, run_id="run-legacy", owner="candidate-1",
                phase=CareerLoopPhase.INTERVIEW_APPROVAL,
                kind=HumanActionKind.APPROVE_INTERVIEW, details=APPROVAL_DETAILS)
    for trigger in (
        "trg_candidate_interview_action_revision_insert",
        "trg_candidate_interview_action_revision_delete",
        "trg_candidate_interview_action_revision_update",
    ):
        database.connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
    database.connection.execute("DROP TABLE candidate_interview_action_revisions")
    database.connection.commit()
    database.close()
    read_database = SQLiteDatabase.open_read_only(str(path))
    try:
        with pytest.raises(sqlite3.OperationalError, match="no such table"):
            SQLiteCandidateRunStatusProjection(read_database).list_interview_actions(
                user_id="candidate-1"
            )
    finally:
        read_database.close()
    writable = SQLiteDatabase(str(path))
    SQLiteCareerLoopRepository(writable)
    assert writable.connection.execute(
        "SELECT revision FROM candidate_interview_action_revisions WHERE candidate_id = ?",
        ("candidate-1",),
    ).fetchone()[0] == 1
    writable.close()


def test_candidate_http_inbox_returns_stale_cursor_conflict():
    class StaleInbox:
        def list_interview_actions(self, **_kwargs):
            raise CandidateInterviewActionCursorStaleError("private storage detail")
    app = CandidateApprovalWSGIApp(
        StaleInbox(),
        resolve_bearer=lambda token: "candidate-1" if token == "owner-token" else None,
    )
    (status, headers), body = _request(app, query="after=run-1&revision=4")
    assert status == "409 Conflict"
    assert body == {"error": "interview_action_cursor_stale"}
    assert all("private storage detail" not in value for _, value in headers)


def test_candidate_browser_reloads_after_a_stale_interview_action_cursor():
    pytest.importorskip("playwright.sync_api")
    from threading import Thread
    from urllib.parse import parse_qs
    from wsgiref.simple_server import make_server
    from playwright.sync_api import sync_playwright
    item = {
        "run_id": "run-browser-stale", "state_version": 3,
        "phase": "interview_approval", "action_kind": "approve_interview",
        "title": "Approve interview", "event_id": "event-browser-stale",
        "employer": "Sandbox GmbH", "event_type": "interview", "location": "",
        "local_date": "2026-12-08", "local_start_time": "10:00:00",
        "timezone": "Europe/Berlin", "status": "proposed",
    }
    def wsgi(environ, start_response):
        if environ.get("PATH_INFO") == "/sandbox/candidate":
            start_response("200 OK", [("Content-Type", "text/html; charset=utf-8")])
            return [candidate_sandbox_html()]
        if environ.get("PATH_INFO") == "/v1/candidate/interview-actions":
            assert environ.get("HTTP_AUTHORIZATION") == "Bearer owner-token"
            query = parse_qs(environ.get("QUERY_STRING", ""))
            if "after" in query:
                assert query == {"after": ["run-browser-stale"], "revision": ["4"], "limit": ["25"]}
                status, payload = "409 Conflict", {"error": "interview_action_cursor_stale"}
            else:
                status, payload = "200 OK", {
                    "schema_version": 1, "revision": "4",
                    "items": [item], "next_after": "run-browser-stale",
                }
            start_response(status, [("Content-Type", "application/json"), ("Cache-Control", "no-store")])
            return [json.dumps(payload).encode()]
        start_response("404 Not Found", [("Content-Type", "application/json")])
        return [b'{"error":"not_found"}']
    server = make_server("127.0.0.1", 0, wsgi)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/sandbox/candidate")
            page.fill("#token", "owner-token")
            page.click("#load-interview-actions")
            page.wait_for_function(
                "() => !document.getElementById('next-interview-actions').disabled"
            )
            page.click("#next-interview-actions")
            page.wait_for_function(
                "() => document.getElementById('interview-actions-state').textContent.includes('Reload the first page')"
            )
            assert page.locator("#next-interview-actions").is_disabled()
            assert page.locator("#interview-actions").inner_text() == ""
            browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()
