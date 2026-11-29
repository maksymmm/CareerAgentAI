from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

import pytest

from career_agent_ai.application.api.candidate_approval_api import (
    CandidateApprovalWSGIApp,
    candidate_approval_openapi_document,
)
from career_agent_ai.application.api.candidate_sandbox_ui import candidate_sandbox_html
from career_agent_ai.application.runtime.composition import RuntimeCandidateApp
from career_agent_ai.application.storage.sqlite_career_loop_repository import (
    SQLiteCareerLoopRepository,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase


_TITLE = "Reconcile ambiguous interview/calendar response"
_INSTRUCTION = (
    "Verify with the calendar provider whether the interview "
    "acceptance was recorded before continuing."
)


def _payload(run_id="run-1", owner="candidate-1", phase="interview_reconciliation"):
    return {
        "serialization_version": 3,
        "run_id": run_id,
        "version": 17,
        "request": {
            "user_id": owner,
            "keyword": "engineer",
            "candidate_profile": "Synthetic candidate profile",
            "location": "Karlsruhe",
            "sender": "",
            "recipient": "",
            "message_subject": "Application follow-up",
            "message_body": "Synthetic message",
            "schedule_event_id": "event-1",
        },
        "phase": phase,
        "pending_human_action": {
            "kind": "reconcile_interview_response",
            "title": _TITLE,
            "details": {
                "operation_id": f"{run_id}:interview-accept",
                "event_id": "event-1",
                "employer": "Example GmbH",
                "local_date": "2026-12-01",
                "local_start_time": "10:30:00",
                "timezone": "Europe/Berlin",
                "instruction": _INSTRUCTION,
                "provider_event_id": "private-provider-event",
            },
        },
        "approved_human_action": None,
        "last_error": "private internal error",
        "created_at": "2026-11-28T19:00:00+00:00",
        "updated_at": "2026-11-28T19:01:00+00:00",
    }


def _seed(path: Path, *, run_id="run-1", owner="candidate-1", payload=None):
    database = SQLiteDatabase(str(path))
    SQLiteCareerLoopRepository(database)
    value = _payload(run_id=run_id, owner=owner) if payload is None else payload
    database.connection.execute(
        """
        INSERT INTO autonomous_career_loops (
            run_id, owner_user_id, phase, payload_json, updated_at, version
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            owner,
            value["phase"],
            json.dumps(value),
            datetime.now(timezone.utc).isoformat(),
            17,
        ),
    )
    database.connection.commit()
    database.close()


def test_runtime_returns_exact_owner_scoped_intent_without_private_provider_ids(tmp_path):
    path = tmp_path / "candidate.sqlite"
    _seed(path)
    baseline = path.read_bytes()
    with RuntimeCandidateApp(
        database_path=str(path), jobs=(), resolve_bearer=lambda _: None
    ) as runtime:
        intent = runtime.get_interview_reconciliation_intent(
            "run-1", user_id="candidate-1"
        )
    assert intent == {
        "schema_version": 1,
        "run_id": "run-1",
        "state_version": 17,
        "phase": "interview_reconciliation",
        "action_kind": "reconcile_interview_response",
        "title": _TITLE,
        "details": {
            "event_id": "event-1",
            "employer": "Example GmbH",
            "local_date": "2026-12-01",
            "local_start_time": "10:30:00",
            "timezone": "Europe/Berlin",
            "instruction": _INSTRUCTION,
        },
    }
    assert "operation_id" not in str(intent)
    assert "provider_event_id" not in str(intent)
    assert "private-provider-event" not in str(intent)
    assert "private internal error" not in str(intent)
    assert path.read_bytes() == baseline


def test_foreign_malformed_payload_is_not_decoded_and_missing_storage_is_not_created(tmp_path):
    path = tmp_path / "foreign.sqlite"
    database = SQLiteDatabase(str(path))
    SQLiteCareerLoopRepository(database)
    database.connection.execute(
        """
        INSERT INTO autonomous_career_loops (
            run_id, owner_user_id, phase, payload_json, updated_at, version
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        ("foreign-run", "candidate-2", "interview_reconciliation",
         "{malformed foreign payload", "2026-11-28T19:00:00+00:00", 17),
    )
    database.connection.commit()
    database.close()
    with RuntimeCandidateApp(
        database_path=str(path), jobs=(), resolve_bearer=lambda _: None
    ) as runtime:
        with pytest.raises(KeyError):
            runtime.get_interview_reconciliation_intent(
                "foreign-run", user_id="candidate-1"
            )
        with pytest.raises(KeyError):
            runtime.get_interview_reconciliation_intent(
                "missing-run", user_id="candidate-1"
            )
    missing = tmp_path / "missing.sqlite"
    with RuntimeCandidateApp(
        database_path=str(missing), jobs=(), resolve_bearer=lambda _: None
    ) as runtime:
        with pytest.raises(sqlite3.OperationalError):
            runtime.get_interview_reconciliation_intent(
                "run-1", user_id="candidate-1"
            )
    assert not missing.exists()


@pytest.mark.parametrize(
    "mutation",
    [
        lambda value: value["pending_human_action"]["details"].update(local_date="2026-02-30"),
        lambda value: value["pending_human_action"]["details"].update(timezone="Not/AZone"),
        lambda value: value["pending_human_action"]["details"].update(event_id="other-event"),
        lambda value: value["pending_human_action"]["details"].update(operation_id=""),
        lambda value: value.update(version=True),
        lambda value: value["request"].update(user_id="candidate-2"),
    ],
)
def test_malformed_owned_intent_fails_closed(tmp_path, mutation):
    path = tmp_path / "malformed.sqlite"
    value = _payload()
    mutation(value)
    _seed(path, payload=value)
    with RuntimeCandidateApp(
        database_path=str(path), jobs=(), resolve_bearer=lambda _: None
    ) as runtime:
        with pytest.raises(ValueError, match="Persisted interview reconciliation intent is malformed"):
            runtime.get_interview_reconciliation_intent(
                "run-1", user_id="candidate-1"
            )


def _request(app, *, method="GET", token="valid", path="/v1/candidate/runs/run-1/interview-reconciliation-intent", query=""):
    statuses = []
    headers = {}

    def start_response(status, response_headers):
        statuses.append(status)
        headers.update(response_headers)

    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "QUERY_STRING": query,
        "HTTP_AUTHORIZATION": f"Bearer {token}" if token else "",
        "CONTENT_LENGTH": "0",
        "CONTENT_TYPE": "application/json",
        "wsgi.input": BytesIO(b""),
    }
    body = b"".join(app(environ, start_response))
    return statuses[0], headers, json.loads(body)


def test_http_intent_is_authenticated_read_only_and_get_only():
    expected = {
        "schema_version": 1,
        "run_id": "run-1",
        "state_version": 17,
        "phase": "interview_reconciliation",
        "action_kind": "reconcile_interview_response",
        "title": _TITLE,
        "details": {
            "event_id": "event-1",
            "employer": "Example GmbH",
            "local_date": "2026-12-01",
            "local_start_time": "10:30:00",
            "timezone": "Europe/Berlin",
            "instruction": _INSTRUCTION,
        },
    }

    class Loop:
        def get_interview_reconciliation_intent(self, run_id, *, user_id):
            assert (run_id, user_id) == ("run-1", "candidate-1")
            return expected

    app = CandidateApprovalWSGIApp(
        Loop(), resolve_bearer=lambda token: "candidate-1" if token == "valid" else None
    )
    status, headers, body = _request(app)
    assert status == "200 OK"
    assert headers["Cache-Control"] == "no-store"
    assert body == expected
    assert _request(app, token=None)[0] == "401 Unauthorized"
    assert _request(app, method="POST")[0] == "405 Method Not Allowed"
    assert _request(app, query="provider_event_id=private")[0] == "400 Bad Request"

    class Missing:
        def get_interview_reconciliation_intent(self, run_id, *, user_id):
            raise KeyError(run_id)

    missing = CandidateApprovalWSGIApp(
        Missing(), resolve_bearer=lambda token: "candidate-1" if token == "valid" else None
    )
    assert _request(missing)[0] == "404 Not Found"


def test_openapi_documents_closed_intent_contract_and_no_provider_identifiers():
    path = "/v1/candidate/runs/{run_id}/interview-reconciliation-intent"
    operation = candidate_approval_openapi_document()["paths"][path]["get"]
    assert operation["security"] == [{"bearerAuth": []}]
    schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
    assert schema["additionalProperties"] is False
    assert schema["required"] == [
        "schema_version", "run_id", "state_version", "phase",
        "action_kind", "title", "details",
    ]
    details = schema["properties"]["details"]
    assert details["additionalProperties"] is False
    assert details["required"] == [
        "event_id", "employer", "local_date", "local_start_time", "timezone", "instruction"
    ]
    assert "operation_id" not in details["properties"]
    assert "provider_event_id" not in details["properties"]


def test_chromium_requires_exact_intent_before_attestation_and_clears_on_run_change():
    from playwright.sync_api import sync_playwright

    html = candidate_sandbox_html().decode("utf-8")
    status = {
        "schema_version": 1,
        "run_id": "run-1",
        "state_version": 17,
        "phase": "interview_reconciliation",
        "waiting_for_human": True,
        "terminal": False,
    }
    intent = {
        "schema_version": 1,
        "run_id": "run-1",
        "state_version": 17,
        "phase": "interview_reconciliation",
        "action_kind": "reconcile_interview_response",
        "title": _TITLE,
        "details": {
            "event_id": "event-1",
            "employer": "Example GmbH",
            "local_date": "2026-12-01",
            "local_start_time": "10:30:00",
            "timezone": "Europe/Berlin",
            "instruction": _INSTRUCTION,
        },
    }
    requests = []

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()

        def route_request(route):
            request = route.request
            requests.append((request.method, request.url))
            if request.url.endswith("/sandbox/candidate"):
                route.fulfill(status=200, content_type="text/html", body=html)
            elif request.url.endswith("/v1/candidate/runs/run-1/status"):
                route.fulfill(status=200, json=status)
            elif request.url.endswith("/v1/candidate/runs/run-1/interview-reconciliation-intent"):
                route.fulfill(status=200, json=intent)
            else:
                route.fulfill(status=404, json={"error": "not_found"})

        page.route("**/*", route_request)
        page.goto("http://candidate.test/sandbox/candidate")
        page.locator("#token").fill("sandbox-token")
        page.locator("#run-id").fill("run-1")
        page.locator("#status").click()
        page.wait_for_function(
            "() => document.getElementById('interview-reconciliation-intent').textContent.includes('Example GmbH')"
        )
        assert page.locator("#interview-reconciliation-verified").is_enabled()
        assert page.locator("#confirm-calendar-completed").is_disabled()
        page.locator("#interview-reconciliation-verified").check()
        assert page.locator("#confirm-calendar-completed").is_enabled()
        page.locator("#run-id").fill("run-2")
        assert page.locator("#interview-reconciliation-intent").inner_text() == ""
        assert page.locator("#interview-reconciliation-verified").is_disabled()
        assert page.locator("#confirm-calendar-completed").is_disabled()
        assert all(method == "GET" for method, _ in requests)
        browser.close()


def test_ci_runs_independent_coverage_gate_after_the_test_step():
    workflow = (Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml").read_text()
    assert "id: install" in workflow
    assert "if: always() && !cancelled() && steps.install.outcome == 'success'" in workflow
    assert "python -m coverage report --precision=2 --fail-under=90" in workflow
