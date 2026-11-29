from __future__ import annotations

from datetime import datetime, timezone
from io import BytesIO
import json
from threading import Thread
from wsgiref.simple_server import WSGIRequestHandler, make_server

import pytest

from career_agent_ai.application.career.autonomous_loop_models import (
    CareerLoopPhase,
    CareerLoopRequest,
)
from career_agent_ai.application.communication import MessageDirection
from career_agent_ai.application.external_actions import ExternalActionStatus
from career_agent_ai.application.jobs.company import Company
from career_agent_ai.application.jobs.job import Job
from career_agent_ai.application.jobs.location import Location
from career_agent_ai.application.runtime.composition import RuntimeCandidateApp
from career_agent_ai.application.storage.sqlite_career_loop_repository import (
    SQLiteCareerLoopRepository,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_sandbox_communication_provider import (
    SandboxCommunicationOutcome,
)

NOW = datetime(2026, 11, 10, 9, 0, tzinfo=timezone.utc)
OWNER = "candidate-1"


class QuietHandler(WSGIRequestHandler):
    def log_message(self, format, *args):
        pass


def _stop_server(server, thread):
    if server is None:
        return
    server.shutdown()
    if thread is not None:
        thread.join(timeout=5)
        assert not thread.is_alive()
    server.server_close()


def _request(app, *, method, path, body=None):
    statuses = []
    encoded = b"" if body is None else json.dumps(body).encode("utf-8")
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "CONTENT_LENGTH": str(len(encoded)),
        "CONTENT_TYPE": "application/json",
        "HTTP_AUTHORIZATION": "Bearer owner",
        "wsgi.input": BytesIO(encoded),
    }
    response = b"".join(
        app(environ, lambda status, headers: statuses.append((status, headers)))
    )
    return statuses[0][0], json.loads(response)


def _message_evidence(path):
    database = SQLiteDatabase.open_read_only(str(path))
    try:
        connection = database.connection
        intents = connection.execute(
            "SELECT operation_id, fingerprint FROM sandbox_communication_intents "
            "ORDER BY operation_id"
        ).fetchall()
        attempts = connection.execute(
            "SELECT operation_id, attempt_no, outcome "
            "FROM sandbox_communication_attempts ORDER BY operation_id, attempt_no"
        ).fetchall()
        deliveries = connection.execute(
            "SELECT operation_id, fingerprint, message_id, action, replays "
            "FROM sandbox_communication_deliveries ORDER BY operation_id"
        ).fetchall()
        operations = connection.execute(
            "SELECT action_type, status FROM external_action_operations ORDER BY action_type"
        ).fetchall()
        messages = connection.execute(
            "SELECT message_id, direction, subject, body "
            "FROM communication_messages ORDER BY message_id"
        ).fetchall()
        provider_messages = connection.execute(
            "SELECT message_id, direction, subject, body FROM sandbox_communication_messages "
            "ORDER BY message_id"
        ).fetchall()
        return intents, attempts, deliveries, operations, messages, provider_messages
    finally:
        database.close()


def test_candidate_message_draft_edit_survives_fresh_browser_and_runtime_restart(
    tmp_path,
):
    """Persist an edited draft, retire its old approval, and resume after restart."""
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    from playwright.sync_api import expect

    database_path = str(tmp_path / "candidate-message-draft-restart.sqlite")
    jobs = (
        Job.create(
            job_id="message-draft-restart-job",
            title="Platform Engineer",
            company=Company("message-draft-restart-company", "Sandbox Systems"),
            location=Location("Germany", "Berlin"),
            description="platform engineering",
            created_at=NOW,
        ),
    )
    provider_calls = []

    def successful_delivery(operation_id, attempt):
        provider_calls.append((operation_id, attempt))
        return SandboxCommunicationOutcome.SUCCESS

    def build_runtime():
        return RuntimeCandidateApp(
            database_path=database_path,
            jobs=jobs,
            resolve_bearer=lambda token: OWNER if token == "owner" else None,
            sandbox_communication_outcome_plan=successful_delivery,
        )

    request = CareerLoopRequest(
        user_id=OWNER,
        keyword="platform engineer",
        candidate_profile="Experienced Python platform engineer.",
        location="Berlin",
        sender="candidate@example.test",
        recipient="recruiter@example.test",
        message_subject="Platform engineer application",
        message_body="Hello, I would like to discuss this opportunity.",
    )

    first = build_runtime()
    second = None
    server = None
    server_thread = None
    browser = None
    run_id = None
    port = None
    old_prompt = None
    edited_subject = "Updated platform engineer application"
    edited_body = (
        "Thank you for reviewing my application. I would welcome a discussion "
        "about the platform engineering role."
    )
    before_restart = None

    try:
        started = first.start(
            request,
            run_id="candidate-message-draft-restart",
        )
        assert started.phase is CareerLoopPhase.APPLICATION_APPROVAL
        run_id = started.run_id

        server = make_server("127.0.0.1", 0, first, handler_class=QuietHandler)
        port = server.server_port
        server_thread = Thread(target=server.serve_forever, daemon=True)
        server_thread.start()

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{port}/sandbox/candidate")
            page.locator("#token").fill("owner")
            page.locator("#run-id").fill(run_id)

            page.locator("#status").click()
            expect(page.locator("#run-overview")).to_contain_text("application approval")
            page.locator("#prompt").click()
            expect(page.locator("#approve")).to_be_enabled()
            page.locator("#approve").click()
            expect(page.locator("#result")).to_contain_text('"phase": "message_approval"')

            page.locator("#status").click()
            expect(page.locator("#run-overview")).to_contain_text("message approval")
            page.locator("#prompt").click()
            expect(page.locator("#action-title")).to_contain_text("message")
            expect(page.locator("#message-draft-editor")).to_be_visible()
            expect(page.locator("#approve")).to_be_enabled()

            old_status, old_prompt = _request(
                first,
                method="GET",
                path=f"/v1/candidate/runs/{run_id}/approval",
            )
            assert old_status == "200 OK"
            assert old_prompt["action_kind"] == "approve_message"
            assert old_prompt["details"]["subject"] == request.message_subject
            assert old_prompt["details"]["body"] == request.message_body

            page.locator("#message-draft-subject").fill(edited_subject)
            page.locator("#message-draft-body").fill(edited_body)
            expect(page.locator("#save-message-draft")).to_be_enabled()
            page.locator("#save-message-draft").click()
            expect(page.locator("#result")).to_contain_text('"phase": "message_approval"')
            expect(page.locator("#action-title")).to_contain_text(
                "Draft saved. Load the updated approval prompt."
            )
            expect(page.locator("#approve")).to_be_disabled()
            expect(page.locator("#decline")).to_be_disabled()
            expect(page.locator("#message-draft-editor")).to_be_hidden()

            fresh_status, fresh_prompt = _request(
                first,
                method="GET",
                path=f"/v1/candidate/runs/{run_id}/approval",
            )
            assert fresh_status == "200 OK"
            assert fresh_prompt["state_version"] == old_prompt["state_version"] + 1
            assert fresh_prompt["action_fingerprint"] != old_prompt["action_fingerprint"]
            assert fresh_prompt["details"]["subject"] == edited_subject
            assert fresh_prompt["details"]["body"] == edited_body

            stale_status, stale_body = _request(
                first,
                method="POST",
                path=f"/v1/candidate/runs/{run_id}/approval",
                body={
                    "schema_version": 1,
                    "run_id": run_id,
                    "state_version": old_prompt["state_version"],
                    "action_fingerprint": old_prompt["action_fingerprint"],
                    "decision": "approve",
                },
            )
            assert stale_status == "409 Conflict"
            assert stale_body == {"error": "approval_conflict"}
            assert provider_calls == []

            before_restart = _message_evidence(database_path)
            intents, attempts, deliveries, operations, messages, provider_messages = (
                before_restart
            )
            assert intents == []
            assert attempts == []
            assert deliveries == []
            assert operations == [
                ("application.submit", ExternalActionStatus.SUCCEEDED.value)
            ]
            assert len(messages) == 1
            assert messages[0][1:] == (
                MessageDirection.DRAFT.value,
                edited_subject,
                edited_body,
            )
            assert provider_messages == [(
                messages[0][0],
                MessageDirection.DRAFT.value,
                request.message_subject,
                request.message_body,
            )]

            page.locator("#clear-session").click()
            browser.close()
            browser = None
            _stop_server(server, server_thread)
            server = None
            server_thread = None
            first.close()
            first = None

            second = build_runtime()
            server = make_server("127.0.0.1", port, second, handler_class=QuietHandler)
            server_thread = Thread(target=server.serve_forever, daemon=True)
            server_thread.start()

            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{port}/sandbox/candidate")
            expect(page.locator("#token")).to_have_value("")
            expect(page.locator("#run-id")).to_have_value("")
            page.locator("#token").fill("owner")
            page.locator("#run-id").fill(run_id)

            page.locator("#status").click()
            expect(page.locator("#run-overview")).to_contain_text("message approval")
            page.locator("#prompt").click()
            expect(page.locator("#action-title")).to_contain_text(
                "Review edited recruiter/employer message"
            )
            expect(page.locator("#message-draft-editor")).to_be_visible()
            expect(page.locator("#message-draft-subject")).to_have_value(edited_subject)
            expect(page.locator("#message-draft-body")).to_have_value(edited_body)
            expect(page.locator("#approve")).to_be_enabled()
            expect(page.locator("#save-message-draft")).to_be_disabled()

            restored_status, restored_prompt = _request(
                second,
                method="GET",
                path=f"/v1/candidate/runs/{run_id}/approval",
            )
            assert restored_status == "200 OK"
            assert restored_prompt["state_version"] == fresh_prompt["state_version"]
            assert (
                restored_prompt["action_fingerprint"]
                == fresh_prompt["action_fingerprint"]
            )
            assert restored_prompt["details"]["subject"] == edited_subject
            assert restored_prompt["details"]["body"] == edited_body

            stale_after_restart_status, stale_after_restart_body = _request(
                second,
                method="POST",
                path=f"/v1/candidate/runs/{run_id}/approval",
                body={
                    "schema_version": 1,
                    "run_id": run_id,
                    "state_version": old_prompt["state_version"],
                    "action_fingerprint": old_prompt["action_fingerprint"],
                    "decision": "approve",
                },
            )
            assert stale_after_restart_status == "409 Conflict"
            assert stale_after_restart_body == {"error": "approval_conflict"}
            assert _message_evidence(database_path) == before_restart
            assert provider_calls == []

            page.locator("#approve").click()
            expect(page.locator("#result")).to_contain_text('"phase": "complete"')
            page.locator("#status").click()
            expect(page.locator("#run-overview")).to_contain_text("complete")
            page.locator("#clear-session").click()
            browser.close()
            browser = None
    finally:
        _stop_server(server, server_thread)
        if first is not None:
            first.close()
        if second is not None:
            second.close()

    assert run_id is not None
    assert before_restart is not None
    assert len(provider_calls) == 1
    operation_id, attempt_no = provider_calls[0]
    assert attempt_no == 1

    final_evidence = _message_evidence(database_path)
    intents, attempts, deliveries, operations, messages, provider_messages = final_evidence
    assert len(intents) == 1
    assert attempts == [
        (operation_id, 1, SandboxCommunicationOutcome.SUCCESS.value)
    ]
    assert len(deliveries) == 1
    delivery_operation_id, fingerprint, message_id, action, replays = deliveries[0]
    assert delivery_operation_id == operation_id
    assert action == "send"
    assert replays == 0
    assert operations == [
        ("application.submit", ExternalActionStatus.SUCCEEDED.value),
        ("communication.send", ExternalActionStatus.SUCCEEDED.value),
    ]
    assert messages == [
        (
            message_id,
            MessageDirection.OUTBOUND.value,
            edited_subject,
            edited_body,
        )
    ]
    assert provider_messages == [(
        message_id,
        MessageDirection.OUTBOUND.value,
        edited_subject,
        edited_body,
    )]

    database = SQLiteDatabase(database_path)
    try:
        state = SQLiteCareerLoopRepository(database).get(run_id)
        assert state is not None
        assert state.phase is CareerLoopPhase.COMPLETE
    finally:
        database.close()
