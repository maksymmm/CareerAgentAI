from __future__ import annotations

import json
from io import BytesIO
from threading import Thread
from types import SimpleNamespace
from wsgiref.simple_server import WSGIRequestHandler, make_server

import pytest

from career_agent_ai.application.api import (
    CandidateApprovalWSGIApp,
    candidate_approval_openapi_document,
)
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


def _details() -> dict[str, str]:
    return {
        "operation_id": "operation-internal-1",
        "event_id": "event-internal-1",
        "employer": "Example GmbH",
        "local_date": "2026-12-03",
        "local_start_time": "10:30:00",
        "timezone": "Europe/Berlin",
        "instruction": "Verify whether the approved interview response reached the calendar.",
    }


def _seed(
    path,
    *,
    owner: str = "candidate-1",
    run_id: str = "run-1",
    phase: CareerLoopPhase = CareerLoopPhase.INTERVIEW_RECONCILIATION,
    details: dict[str, str] | None = None,
) -> None:
    database = SQLiteDatabase(str(path))
    repository = SQLiteCareerLoopRepository(database)
    action = None
    if phase is CareerLoopPhase.INTERVIEW_RECONCILIATION:
        action = HumanActionEvent(
            kind=HumanActionKind.RECONCILE_INTERVIEW_RESPONSE,
            title="Reconcile ambiguous interview/calendar response",
            details=_details() if details is None else details,
        )
    state = CareerLoopState(
        run_id=run_id,
        request=CareerLoopRequest(
            user_id=owner,
            keyword="software engineer",
            candidate_profile="Synthetic candidate profile",
            schedule_event_id="event-internal-1",
        ),
        phase=phase,
        pending_human_action=action,
    )
    repository.save(state)
    database.close()


def _request(app, *, method="GET", path="/v1/candidate/runs/run-1/interview-reconciliation",
             token="valid", query="", body=None):
    statuses = []
    encoded = b"" if body is None else json.dumps(body).encode("utf-8")
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "QUERY_STRING": query,
        "HTTP_AUTHORIZATION": "Bearer " + token if token else "",
        "CONTENT_LENGTH": str(len(encoded)),
        "CONTENT_TYPE": "application/json",
        "wsgi.input": BytesIO(encoded),
    }
    response = b"".join(
        app(environ, lambda status, headers: statuses.append((status, headers)))
    )
    return statuses[0], json.loads(response)


def test_projection_returns_only_owned_pending_interview_context(tmp_path):
    path = tmp_path / "interview-intent.sqlite"
    _seed(path)
    baseline = path.read_bytes()
    database = SQLiteDatabase.open_read_only(str(path))
    try:
        result = SQLiteCandidateRunStatusProjection(
            database
        ).get_interview_reconciliation_intent("run-1", user_id="candidate-1")
    finally:
        database.close()

    assert result == {
        "schema_version": 1,
        "run_id": "run-1",
        "state_version": 1,
        "pending": True,
        "action_kind": "reconcile_interview_response",
        "title": "Reconcile ambiguous interview/calendar response",
        "employer": "Example GmbH",
        "local_date": "2026-12-03",
        "local_start_time": "10:30:00",
        "timezone": "Europe/Berlin",
        "instruction": "Verify whether the approved interview response reached the calendar.",
    }
    assert "operation_id" not in result
    assert "event_id" not in result
    assert path.read_bytes() == baseline


def test_projection_returns_minimal_empty_snapshot_outside_reconciliation(tmp_path):
    path = tmp_path / "not-pending.sqlite"
    _seed(path, phase=CareerLoopPhase.TRACK)
    database = SQLiteDatabase.open_read_only(str(path))
    try:
        result = SQLiteCandidateRunStatusProjection(
            database
        ).get_interview_reconciliation_intent("run-1", user_id="candidate-1")
    finally:
        database.close()
    assert result == {
        "schema_version": 1,
        "run_id": "run-1",
        "state_version": 1,
        "pending": False,
    }


def test_foreign_corrupt_intent_is_hidden_before_payload_decode(tmp_path):
    path = tmp_path / "foreign-corrupt.sqlite"
    _seed(path, owner="other-candidate")
    database = SQLiteDatabase(str(path))
    database.connection.execute(
        "UPDATE autonomous_career_loops SET payload_json = ? WHERE run_id = ?",
        ("not-json", "run-1"),
    )
    database.connection.commit()
    database.close()

    database = SQLiteDatabase.open_read_only(str(path))
    try:
        with pytest.raises(KeyError):
            SQLiteCandidateRunStatusProjection(
                database
            ).get_interview_reconciliation_intent("run-1", user_id="candidate-1")
    finally:
        database.close()


def test_owned_malformed_interview_intent_fails_closed(tmp_path):
    path = tmp_path / "owned-corrupt.sqlite"
    _seed(path)
    database = SQLiteDatabase(str(path))
    row = database.connection.execute(
        "SELECT payload_json FROM autonomous_career_loops WHERE run_id = ?",
        ("run-1",),
    ).fetchone()
    payload = json.loads(row[0])
    payload["pending_human_action"]["details"].pop("event_id")
    database.connection.execute(
        "UPDATE autonomous_career_loops SET payload_json = ? WHERE run_id = ?",
        (json.dumps(payload, sort_keys=True, separators=(",", ":")), "run-1"),
    )
    database.connection.commit()
    database.close()

    database = SQLiteDatabase.open_read_only(str(path))
    try:
        with pytest.raises(ValueError, match="Persisted interview intent event_id"):
            SQLiteCandidateRunStatusProjection(
                database
            ).get_interview_reconciliation_intent("run-1", user_id="candidate-1")
    finally:
        database.close()


def test_owned_event_mismatch_fails_closed(tmp_path):
    path = tmp_path / "event-mismatch.sqlite"
    _seed(path)
    database = SQLiteDatabase(str(path))
    row = database.connection.execute(
        "SELECT payload_json FROM autonomous_career_loops WHERE run_id = ?",
        ("run-1",),
    ).fetchone()
    payload = json.loads(row[0])
    payload["pending_human_action"]["details"]["event_id"] = "event-other-1"
    database.connection.execute(
        "UPDATE autonomous_career_loops SET payload_json = ? WHERE run_id = ?",
        (json.dumps(payload, sort_keys=True, separators=(",", ":")), "run-1"),
    )
    database.connection.commit()
    database.close()

    database = SQLiteDatabase.open_read_only(str(path))
    try:
        with pytest.raises(ValueError, match="event binding"):
            SQLiteCandidateRunStatusProjection(
                database
            ).get_interview_reconciliation_intent("run-1", user_id="candidate-1")
    finally:
        database.close()


def test_runtime_http_get_restores_intent_without_writable_storage(tmp_path):
    path = tmp_path / "runtime-intent.sqlite"
    _seed(path)
    baseline = path.read_bytes()
    runtime = RuntimeCandidateApp(
        database_path=str(path),
        jobs=(),
        resolve_bearer=lambda token: "candidate-1" if token == "valid" else None,
    )
    try:
        (status, headers), body = _request(runtime)
    finally:
        runtime.close()

    assert status == "200 OK"
    assert ("Cache-Control", "no-store") in headers
    assert body["state_version"] == 1
    assert body["pending"] is True
    assert body["employer"] == "Example GmbH"
    assert "operation_id" not in body
    assert "event_id" not in body
    assert path.read_bytes() == baseline


def test_runtime_http_intent_route_rejects_query_and_non_get_post_methods(tmp_path):
    path = tmp_path / "runtime-methods.sqlite"
    _seed(path)
    runtime = RuntimeCandidateApp(
        database_path=str(path),
        jobs=(),
        resolve_bearer=lambda token: "candidate-1" if token == "valid" else None,
    )
    try:
        (query_status, _), query_body = _request(runtime, query="owner=other")
        (method_status, method_headers), method_body = _request(
            runtime, method="DELETE"
        )
    finally:
        runtime.close()

    assert query_status == "400 Bad Request"
    assert query_body == {"error": "invalid_request"}
    assert method_status == "405 Method Not Allowed"
    assert ("Allow", "GET, POST") in method_headers
    assert method_body == {"error": "method_not_allowed"}


def test_missing_storage_is_not_created_by_intent_discovery(tmp_path):
    path = tmp_path / "missing.sqlite"
    runtime = RuntimeCandidateApp(
        database_path=str(path),
        jobs=(),
        resolve_bearer=lambda token: "candidate-1" if token == "valid" else None,
    )
    try:
        (status, _), body = _request(runtime)
    finally:
        runtime.close()
    assert status == "500 Internal Server Error"
    assert body == {"error": "internal_error"}
    assert not path.exists()


def test_openapi_documents_owner_scoped_read_only_intent_and_post_reconciliation():
    route = candidate_approval_openapi_document()["paths"][
        "/v1/candidate/runs/{run_id}/interview-reconciliation"
    ]
    assert route["get"]["security"] == [{"bearerAuth": []}]
    schema = route["get"]["responses"]["200"]["content"]["application/json"]["schema"]
    assert len(schema["oneOf"]) == 2
    assert schema["oneOf"][1]["properties"]["pending"]["const"] is True
    assert "operation_id" not in schema["oneOf"][1]["properties"]
    assert route["post"]["operationId"] == "resolveCandidateInterviewReconciliation"


class _ReconciliationLoop:
    def __init__(self):
        self.status_version = 23
        self.intent_version_offset = 0
        self.resolutions = []

    def get_candidate_run_status(self, run_id, *, user_id):
        assert (run_id, user_id) == ("run-1", "candidate-1")
        return {
            "schema_version": 1,
            "run_id": run_id,
            "state_version": self.status_version,
            "phase": "interview_reconciliation",
            "waiting_for_human": True,
            "terminal": False,
        }

    def get_candidate_interview_reconciliation_intent(self, run_id, *, user_id):
        assert (run_id, user_id) == ("run-1", "candidate-1")
        return {
            "schema_version": 1,
            "run_id": run_id,
            "state_version": self.status_version + self.intent_version_offset,
            "pending": True,
            "action_kind": "reconcile_interview_response",
            "title": "Reconcile ambiguous interview/calendar response",
            "employer": "Example GmbH 🚀",
            "local_date": "2026-12-03",
            "local_start_time": "10:30:00",
            "timezone": "Europe/Berlin",
            "instruction": "Verify whether the approved interview response reached the calendar.",
        }

    def resolve_interview_reconciliation(self, run_id, **kwargs):
        self.resolutions.append((run_id, kwargs))
        return SimpleNamespace(run_id=run_id, phase=SimpleNamespace(value="complete"))


class _QuietHandler(WSGIRequestHandler):
    def log_message(self, format, *args):
        pass


def test_browser_restores_interview_intent_after_reload_and_rejects_stale_version():
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    loop = _ReconciliationLoop()
    application = CandidateApprovalWSGIApp(
        loop,
        resolve_bearer=lambda token: "candidate-1" if token == "valid" else None,
    )
    server = make_server("127.0.0.1", 0, application, handler_class=_QuietHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/sandbox/candidate")
            page.locator("#token").fill("valid")
            page.locator("#run-id").fill("run-1")
            page.locator("#status").click()
            page.locator("#interview-reconciliation-intent").get_by_text(
                "Example GmbH", exact=False
            ).wait_for()
            first_intent = page.locator("#interview-reconciliation-intent").text_content()
            assert "🚀" in first_intent
            assert "operation-internal-1" not in first_intent
            assert "event-internal-1" not in first_intent

            # A browser reload loses all tab state; the durable intent is rediscovered.
            page.reload()
            page.locator("#token").fill("valid")
            page.locator("#run-id").fill("run-1")
            page.locator("#status").click()
            page.locator("#interview-reconciliation-intent").get_by_text(
                "Example GmbH", exact=False
            ).wait_for()

            loop.intent_version_offset = -1
            page.locator("#status").click()
            page.locator("#result").get_by_text(
                "Pending interview reconciliation intent is stale or malformed", exact=False
            ).wait_for()
            assert page.locator("#confirm-calendar-completed").is_disabled()
            assert page.locator("#confirm-calendar-not-completed").is_disabled()

            loop.intent_version_offset = 0
            page.locator("#status").click()
            page.locator("#interview-reconciliation-intent").get_by_text(
                "Example GmbH", exact=False
            ).wait_for()
            page.locator("#provider-event-id").fill("stale-version-23-evidence")
            loop.status_version = 29
            page.locator("#status").click()
            page.locator("#run-overview").get_by_text("version 29").wait_for()
            assert page.locator("#provider-event-id").input_value() == ""

            page.locator("#provider-event-id").fill("stale-calendar-evidence")
            page.locator("#token").fill("changed")
            assert page.locator("#provider-event-id").input_value() == ""
            assert page.locator("#confirm-calendar-completed").is_disabled()
            page.locator("#token").fill("valid")
            page.locator("#status").click()
            page.locator("#interview-reconciliation-intent").get_by_text(
                "Example GmbH", exact=False
            ).wait_for()
            page.locator("#interview-reconciliation-verified").check()
            page.locator("#confirm-calendar-not-completed").click()
            page.locator("#result").get_by_text('"phase": "complete"').wait_for()
            assert page.locator("#provider-event-id").input_value() == ""
            assert page.locator("#confirm-calendar-completed").is_disabled()
            assert page.locator("#confirm-calendar-not-completed").is_disabled()
            browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=10)
        server.server_close()

    assert loop.resolutions == [("run-1", {
        "user_id": "candidate-1",
        "completed": False,
        "provider_event_id": None,
        "expected_state_version": 29,
    })]
