from __future__ import annotations

import hashlib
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


_TITLE = "Reconcile ambiguous recruiter/employer message delivery"
_INSTRUCTION = (
    "Verify with the communication provider whether this exact "
    "message was delivered before continuing."
)


def _details():
    sender = "candidate@example.test"
    recipient = "jobs@example.test"
    subject = "Application follow-up"
    body = "Hello,\nI remain interested in this opportunity."
    digest = hashlib.sha256(
        (sender + "\n" + recipient + "\n" + subject + "\n" + body).encode("utf-8")
    ).hexdigest()
    return {
        "operation_id": "run-1:message-send",
        "message_id": "message-1",
        "sender": sender,
        "recipient": recipient,
        "subject": subject,
        "body": body,
        "content_sha256": digest,
        "instruction": _INSTRUCTION,
        "provider_message_id": "private-provider-message",
    }


def _payload(run_id="run-1", owner="candidate-1", phase="message_reconciliation"):
    return {
        "serialization_version": 3,
        "run_id": run_id,
        "version": 17,
        "request": {
            "user_id": owner,
            "keyword": "engineer",
            "candidate_profile": "Synthetic candidate profile",
            "location": "Karlsruhe",
            "sender": "candidate@example.test",
            "recipient": "jobs@example.test",
            "message_subject": "Application follow-up",
            "message_body": "Synthetic original request",
            "schedule_event_id": None,
        },
        "phase": phase,
        "message_id": "message-1",
        "pending_human_action": {
            "kind": "reconcile_message_delivery",
            "title": _TITLE,
            "details": _details(),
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


def test_runtime_returns_exact_message_intent_without_provider_or_operation_ids(tmp_path):
    path = tmp_path / "candidate.sqlite"
    _seed(path)
    baseline = path.read_bytes()
    with RuntimeCandidateApp(
        database_path=str(path), jobs=(), resolve_bearer=lambda _: None
    ) as runtime:
        intent = runtime.get_message_reconciliation_intent(
            "run-1", user_id="candidate-1"
        )
    details = _details()
    expected = {
        "schema_version": 1,
        "run_id": "run-1",
        "state_version": 17,
        "phase": "message_reconciliation",
        "action_kind": "reconcile_message_delivery",
        "title": _TITLE,
        "details": {
            "message_id": details["message_id"],
            "sender": details["sender"],
            "recipient": details["recipient"],
            "subject": details["subject"],
            "body": details["body"],
            "content_sha256": details["content_sha256"],
            "instruction": _INSTRUCTION,
        },
    }
    assert intent == expected
    assert "operation_id" not in str(intent)
    assert "provider_message_id" not in str(intent)
    assert "private-provider-message" not in str(intent)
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
        ("foreign-run", "candidate-2", "message_reconciliation",
         "{malformed foreign payload", "2026-11-28T19:00:00+00:00", 17),
    )
    database.connection.commit()
    database.close()
    with RuntimeCandidateApp(
        database_path=str(path), jobs=(), resolve_bearer=lambda _: None
    ) as runtime:
        with pytest.raises(KeyError):
            runtime.get_message_reconciliation_intent(
                "foreign-run", user_id="candidate-1"
            )
        with pytest.raises(KeyError):
            runtime.get_message_reconciliation_intent(
                "missing-run", user_id="candidate-1"
            )
    missing = tmp_path / "missing.sqlite"
    with RuntimeCandidateApp(
        database_path=str(missing), jobs=(), resolve_bearer=lambda _: None
    ) as runtime:
        with pytest.raises(sqlite3.OperationalError):
            runtime.get_message_reconciliation_intent(
                "run-1", user_id="candidate-1"
            )
    assert not missing.exists()


@pytest.mark.parametrize(
    "mutation",
    [
        lambda value: value["pending_human_action"]["details"].update(content_sha256="0" * 64),
        lambda value: value["pending_human_action"]["details"].update(message_id="other-message"),
        lambda value: value["pending_human_action"]["details"].update(subject="bad\nsubject"),
        lambda value: value["pending_human_action"]["details"].update(body="bad\rbody"),
        lambda value: value["pending_human_action"]["details"].update(operation_id=""),
        lambda value: value.update(version=True),
        lambda value: value["request"].update(user_id="candidate-2"),
    ],
)
def test_malformed_owned_message_intent_fails_closed(tmp_path, mutation):
    path = tmp_path / "malformed.sqlite"
    value = _payload()
    mutation(value)
    _seed(path, payload=value)
    with RuntimeCandidateApp(
        database_path=str(path), jobs=(), resolve_bearer=lambda _: None
    ) as runtime:
        with pytest.raises(ValueError, match="Persisted message reconciliation intent is malformed"):
            runtime.get_message_reconciliation_intent(
                "run-1", user_id="candidate-1"
            )


def _request(app, *, method="GET", token="valid",
             path="/v1/candidate/runs/run-1/message-reconciliation-intent", query=""):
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


def test_http_message_intent_is_authenticated_read_only_and_get_only():
    details = _details()
    expected = {
        "schema_version": 1,
        "run_id": "run-1",
        "state_version": 17,
        "phase": "message_reconciliation",
        "action_kind": "reconcile_message_delivery",
        "title": _TITLE,
        "details": {key: details[key] for key in (
            "message_id", "sender", "recipient", "subject", "body",
            "content_sha256", "instruction",
        )},
    }

    class Loop:
        def get_message_reconciliation_intent(self, run_id, *, user_id):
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
    assert _request(app, query="provider_message_id=private")[0] == "400 Bad Request"

    class Missing:
        def get_message_reconciliation_intent(self, run_id, *, user_id):
            raise KeyError(run_id)

    missing = CandidateApprovalWSGIApp(
        Missing(), resolve_bearer=lambda token: "candidate-1" if token == "valid" else None
    )
    assert _request(missing)[0] == "404 Not Found"


def test_openapi_documents_closed_message_intent_contract():
    path = "/v1/candidate/runs/{run_id}/message-reconciliation-intent"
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
        "message_id", "sender", "recipient", "subject", "body",
        "content_sha256", "instruction",
    ]
    assert "operation_id" not in details["properties"]
    assert "provider_message_id" not in details["properties"]


def test_chromium_requires_exact_message_intent_before_attestation_and_clears_on_run_change():
    from playwright.sync_api import sync_playwright

    html = candidate_sandbox_html().decode("utf-8")
    details = _details()
    intent = {
        "schema_version": 1,
        "run_id": "run-1",
        "state_version": 17,
        "phase": "message_reconciliation",
        "action_kind": "reconcile_message_delivery",
        "title": _TITLE,
        "details": {key: details[key] for key in (
            "message_id", "sender", "recipient", "subject", "body",
            "content_sha256", "instruction",
        )},
    }
    status = {
        "schema_version": 1,
        "run_id": "run-1",
        "state_version": 17,
        "phase": "message_reconciliation",
        "waiting_for_human": True,
        "terminal": False,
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
            elif request.url.endswith("/v1/candidate/runs/run-1/message-reconciliation-intent"):
                route.fulfill(status=200, json=intent)
            else:
                route.fulfill(status=404, json={"error": "not_found"})

        page.route("**/*", route_request)
        page.goto("http://candidate.test/sandbox/candidate")
        page.locator("#token").fill("sandbox-token")
        page.locator("#run-id").fill("run-1")
        page.locator("#status").click()
        page.wait_for_function(
            "() => document.getElementById('message-reconciliation-intent').textContent.includes('Application follow-up')"
        )
        assert page.locator("#message-reconciliation-verified").is_enabled()
        assert page.locator("#confirm-delivered").is_disabled()
        page.locator("#message-reconciliation-verified").check()
        assert page.locator("#confirm-delivered").is_enabled()
        page.locator("#run-id").fill("run-2")
        assert page.locator("#message-reconciliation-intent").inner_text() == ""
        assert page.locator("#message-reconciliation-verified").is_disabled()
        assert page.locator("#confirm-delivered").is_disabled()
        assert all(method == "GET" for method, _ in requests)
        browser.close()
