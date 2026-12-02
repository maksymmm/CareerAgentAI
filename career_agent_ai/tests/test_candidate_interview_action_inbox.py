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
            user_id="candidate-1", limit=1, after=first["next_after"]
        )
    finally:
        read_database.close()

    assert first["schema_version"] == 1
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
            return {"schema_version": 1, "items": [], "next_after": None}

    inbox = Inbox()
    app = CandidateApprovalWSGIApp(
        inbox,
        resolve_bearer=lambda token: "candidate-1" if token == "owner-token" else None,
    )
    (status, headers), body = _request(app, query="limit=2&after=run-1")
    assert status == "200 OK"
    assert ("Cache-Control", "no-store") in headers
    assert body == {"schema_version": 1, "items": [], "next_after": None}
    assert inbox.calls == [{"user_id": "candidate-1", "limit": 2, "after": "run-1"}]

    for query in (
        "limit=0", "limit=101", "limit=2&limit=3", "phase=interview_approval",
        "owner=candidate-2", "after=", "limit=true",
    ):
        (bad_status, _), _ = _request(app, query=query)
        assert bad_status == "400 Bad Request"
    assert inbox.calls == [{"user_id": "candidate-1", "limit": 2, "after": "run-1"}]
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


def test_openapi_publishes_strict_interview_action_inbox_without_private_identifiers():
    operation = candidate_approval_openapi_document()["paths"][
        "/v1/candidate/interview-actions"
    ]["get"]
    assert operation["operationId"] == "listCandidateInterviewActions"
    assert operation["security"] == [{"bearerAuth": []}]
    assert operation["responses"]["200"]["headers"]["Cache-Control"]["schema"] == {
        "const": "no-store"
    }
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
                "schema_version": 1, "items": items, "next_after": None,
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



def _assert_projection_rejects_interview_details(
    tmp_path, *, run_id, phase, kind, details
):
    path = tmp_path / f"{run_id}.sqlite"
    database = SQLiteDatabase(str(path))
    _save_state(
        SQLiteCareerLoopRepository(database),
        run_id=run_id,
        owner="candidate-1",
        phase=phase,
        kind=kind,
        details=details,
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


@pytest.mark.parametrize(
    "changes",
    [
        pytest.param({"local_date": "2026-02-30"}, id="invalid-calendar-date"),
        pytest.param({"local_start_time": "25:00:00"}, id="invalid-wall-time"),
        pytest.param({"timezone": "Mars/Olympus"}, id="unknown-iana-zone"),
        pytest.param(
            {
                "local_date": "0001-01-01",
                "local_start_time": "00:00:00",
                "timezone": "Europe/Berlin",
                "utc_offset": "+00:53:28",
            },
            id="utc-conversion-outside-datetime-range",
        ),
        pytest.param({"utc_offset": "+02:00"}, id="offset-does-not-match-zone"),
        pytest.param(
            {
                "local_date": "2026-03-29",
                "local_start_time": "02:30:00",
                "utc_offset": "+01:00",
            },
            id="nonexistent-spring-forward-time",
        ),
        pytest.param({"local_end_time": None}, id="partial-end-time"),
        pytest.param({"end_utc_offset": "+02:00"}, id="end-offset-does-not-match-zone"),
        pytest.param({"local_end_time": "09:00:00"}, id="end-before-start"),
    ],
)
def test_projection_rejects_invalid_interview_approval_wall_times(tmp_path, changes):
    details = dict(APPROVAL_DETAILS)
    details.update(changes)
    _assert_projection_rejects_interview_details(
        tmp_path,
        run_id="run-invalid-approval-time",
        phase=CareerLoopPhase.INTERVIEW_APPROVAL,
        kind=HumanActionKind.APPROVE_INTERVIEW,
        details=details,
    )


@pytest.mark.parametrize(
    "changes",
    [
        pytest.param({"local_date": "2026-02-30"}, id="invalid-calendar-date"),
        pytest.param({"local_start_time": "25:00:00"}, id="invalid-wall-time"),
        pytest.param({"timezone": "Mars/Olympus"}, id="unknown-iana-zone"),
        pytest.param(
            {"local_date": "2026-03-29", "local_start_time": "02:30:00"},
            id="nonexistent-spring-forward-time",
        ),
    ],
)
def test_projection_rejects_invalid_interview_reconciliation_wall_times(tmp_path, changes):
    details = dict(RECONCILIATION_DETAILS)
    details.update(changes)
    _assert_projection_rejects_interview_details(
        tmp_path,
        run_id="run-invalid-reconciliation-time",
        phase=CareerLoopPhase.INTERVIEW_RECONCILIATION,
        kind=HumanActionKind.RECONCILE_INTERVIEW_RESPONSE,
        details=details,
    )


def test_projection_accepts_ambiguous_fall_back_time_selected_by_explicit_offset(tmp_path):
    path = tmp_path / "ambiguous-fall-back-time.sqlite"
    database = SQLiteDatabase(str(path))
    details = dict(APPROVAL_DETAILS)
    details.update(
        local_date="2026-10-25",
        local_start_time="02:30:00",
        utc_offset="+01:00",
        local_end_date="2026-10-25",
        local_end_time="03:30:00",
        end_utc_offset="+01:00",
    )
    _save_state(
        SQLiteCareerLoopRepository(database),
        run_id="run-valid-fall-back-time",
        owner="candidate-1",
        phase=CareerLoopPhase.INTERVIEW_APPROVAL,
        kind=HumanActionKind.APPROVE_INTERVIEW,
        details=details,
    )
    database.close()
    read_database = SQLiteDatabase.open_read_only(str(path))
    try:
        page = SQLiteCandidateRunStatusProjection(read_database).list_interview_actions(
            user_id="candidate-1"
        )
    finally:
        read_database.close()
    assert [item["run_id"] for item in page["items"]] == ["run-valid-fall-back-time"]


def test_candidate_browser_rejects_impossible_interview_datetime():
    pytest.importorskip("playwright.sync_api")
    from threading import Thread
    from wsgiref.simple_server import make_server

    from playwright.sync_api import sync_playwright

    malformed = {
        "run_id": "run-browser-invalid-time",
        "state_version": 1,
        "phase": "interview_approval",
        "action_kind": "approve_interview",
        "title": "Review this interview",
        "event_id": "event-browser-invalid-time",
        "employer": "Sandbox GmbH",
        "event_type": "interview",
        "location": "",
        "local_date": "2026-02-30",
        "local_start_time": "10:00:00",
        "timezone": "Europe/Berlin",
        "status": "proposed",
    }

    def wsgi(environ, start_response):
        if environ.get("PATH_INFO") == "/sandbox/candidate":
            start_response("200 OK", [("Content-Type", "text/html; charset=utf-8")])
            return [candidate_sandbox_html()]
        if environ.get("PATH_INFO") == "/v1/candidate/interview-actions":
            assert environ.get("HTTP_AUTHORIZATION") == "Bearer owner-token"
            body = json.dumps({
                "schema_version": 1, "items": [malformed], "next_after": None,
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
            page.wait_for_function(
                "document.querySelector('#interview-actions-state').textContent.includes('Load interview actions to retry.')"
            )
            assert page.locator("#interview-actions li button").count() == 0
            assert page.locator("#interview-actions").get_attribute("aria-busy") == "false"
            assert page.locator("#load-interview-actions").is_enabled()
            browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()



def test_projection_rejects_ambiguous_reconciliation_wall_time_without_offset(tmp_path):
    details = dict(RECONCILIATION_DETAILS)
    details.update(local_date="2026-10-25", local_start_time="02:30:00")
    _assert_projection_rejects_interview_details(
        tmp_path,
        run_id="run-ambiguous-reconciliation-time",
        phase=CareerLoopPhase.INTERVIEW_RECONCILIATION,
        kind=HumanActionKind.RECONCILE_INTERVIEW_RESPONSE,
        details=details,
    )
