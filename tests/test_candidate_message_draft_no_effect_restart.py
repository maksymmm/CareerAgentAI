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
            "SELECT message_id, direction, subject, body "
            "FROM sandbox_communication_messages ORDER BY message_id"
        ).fetchall()
        return intents, attempts, deliveries, operations, messages, provider_messages
    finally:
        database.close()


def test_edited_candidate_message_requires_fresh_approval_after_no_effect_restart(
    tmp_path,
):
    """An edited draft survives a no-effect retry boundary without stale approval."""
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    from playwright.sync_api import expect

    database_path = str(tmp_path / "candidate-message-draft-no-effect-restart.sqlite")
    jobs = (
        Job.create(
            job_id="message-draft-no-effect-job",
            title="Platform Engineer",
            company=Company("message-draft-no-effect-company", "Sandbox Systems"),
            location=Location("Germany", "Berlin"),
            description="platform engineering",
            created_at=NOW,
        ),
    )
    first_plan_calls = []
    second_plan_calls = []

    def first_no_effect_plan(operation_id, attempt):
        first_plan_calls.append((operation_id, attempt))
        if attempt != 1:
            raise AssertionError("the first runtime must not make a second send attempt")
        return SandboxCommunicationOutcome.NO_EFFECT

    def second_success_plan(operation_id, attempt):
        second_plan_calls.append((operation_id, attempt))
        if attempt != 2:
            raise AssertionError(
                "the restarted runtime must only execute the explicitly approved retry"
            )
        return SandboxCommunicationOutcome.SUCCESS

    def build_runtime(plan):
        return RuntimeCandidateApp(
            database_path=database_path,
            jobs=jobs,
            resolve_bearer=lambda token: OWNER if token == "owner" else None,
            sandbox_communication_outcome_plan=plan,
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
    edited_subject = "Updated platform engineer application"
    edited_body = (
        "Thank you for reviewing my application. I would welcome a discussion "
        "about the platform engineering role."
    )

    first = build_runtime(first_no_effect_plan)
    second = None
    server = None
    server_thread = None
    run_id = None
    operation_id = None
    old_prompt = None
    edited_prompt = None
    no_effect_prompt = None
    before_restart = None

    try:
        started = first.start(
            request,
            run_id="candidate-message-draft-no-effect-restart",
        )
        assert started.phase is CareerLoopPhase.APPLICATION_APPROVAL
        run_id = started.run_id

        server = make_server("127.0.0.1", 0, first, handler_class=QuietHandler)
        first_port = server.server_port
        server_thread = Thread(target=server.serve_forever, daemon=True)
        server_thread.start()

        with sync_playwright() as playwright:
            first_browser = playwright.chromium.launch(headless=True)
            try:
                page = first_browser.new_page()
                page.goto(f"http://127.0.0.1:{first_port}/sandbox/candidate")
                page.locator("#token").fill("owner")
                page.locator("#run-id").fill(run_id)

                page.locator("#status").click()
                expect(page.locator("#run-overview")).to_contain_text("application approval")
                page.locator("#prompt").click()
                expect(page.locator("#approve")).to_be_enabled()
                page.locator("#approve").click()
                expect(page.locator("#action-title")).to_contain_text("Decision finished")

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
                expect(page.locator("#result")).to_contain_text(
                    '"phase": "message_approval"'
                )
                expect(page.locator("#approve")).to_be_disabled()
                expect(page.locator("#decline")).to_be_disabled()

                edited_status, edited_prompt = _request(
                    first,
                    method="GET",
                    path=f"/v1/candidate/runs/{run_id}/approval",
                )
                assert edited_status == "200 OK"
                assert edited_prompt["state_version"] == old_prompt["state_version"] + 1
                assert edited_prompt["action_fingerprint"] != old_prompt["action_fingerprint"]
                assert edited_prompt["details"]["subject"] == edited_subject
                assert edited_prompt["details"]["body"] == edited_body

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
                assert first_plan_calls == []
                assert second_plan_calls == []

                page.locator("#prompt").click()
                expect(page.locator("#action-title")).to_contain_text(
                    "Review edited recruiter/employer message"
                )
                expect(page.locator("#message-draft-subject")).to_have_value(
                    edited_subject
                )
                expect(page.locator("#message-draft-body")).to_have_value(edited_body)
                page.locator("#approve").click()
                expect(page.locator("#action-title")).to_contain_text("Decision finished")

                page.locator("#status").click()
                expect(page.locator("#run-overview")).to_contain_text("message approval")
                page.locator("#prompt").click()
                expect(page.locator("#action-title")).to_contain_text("Re-approve")
                expect(page.locator("#approve")).to_be_enabled()

                no_effect_status, no_effect_prompt = _request(
                    first,
                    method="GET",
                    path=f"/v1/candidate/runs/{run_id}/approval",
                )
                assert no_effect_status == "200 OK"
                assert no_effect_prompt["action_kind"] == "approve_message"
                assert no_effect_prompt["state_version"] > edited_prompt["state_version"]
                assert no_effect_prompt["action_fingerprint"] != edited_prompt[
                    "action_fingerprint"
                ]
                assert no_effect_prompt["details"]["subject"] == edited_subject
                assert no_effect_prompt["details"]["body"] == edited_body

                before_restart = _message_evidence(database_path)
                intents, attempts, deliveries, operations, messages, provider_messages = (
                    before_restart
                )
                assert len(intents) == 1
                operation_id, attempt_no, outcome = attempts[0]
                assert (attempt_no, outcome) == (
                    1,
                    SandboxCommunicationOutcome.NO_EFFECT.value,
                )
                assert deliveries == []
                assert operations == [
                    ("application.submit", ExternalActionStatus.SUCCEEDED.value),
                    ("communication.send", ExternalActionStatus.FAILED.value),
                ]
                assert len(messages) == 1
                message_id = messages[0][0]
                assert messages[0][1:] == (
                    MessageDirection.DRAFT.value,
                    edited_subject,
                    edited_body,
                )
                assert provider_messages == [
                    (
                        message_id,
                        MessageDirection.DRAFT.value,
                        request.message_subject,
                        request.message_body,
                    )
                ]
                assert first_plan_calls == [(operation_id, 1)]
                assert second_plan_calls == []

                page.locator("#clear-session").click()
            finally:
                first_browser.close()

        _stop_server(server, server_thread)
        server = None
        server_thread = None
        first.close()
        first = None

        second = build_runtime(second_success_plan)
        assert _message_evidence(database_path) == before_restart

        server = make_server("127.0.0.1", 0, second, handler_class=QuietHandler)
        second_port = server.server_port
        server_thread = Thread(target=server.serve_forever, daemon=True)
        server_thread.start()

        with sync_playwright() as playwright:
            second_browser = playwright.chromium.launch(headless=True)
            try:
                page = second_browser.new_page()
                page.goto(f"http://127.0.0.1:{second_port}/sandbox/candidate")
                expect(page.locator("#token")).to_have_value("")
                expect(page.locator("#run-id")).to_have_value("")
                page.locator("#token").fill("owner")
                page.locator("#run-id").fill(run_id)

                page.locator("#status").click()
                expect(page.locator("#run-overview")).to_contain_text("message approval")
                page.locator("#prompt").click()
                expect(page.locator("#action-title")).to_contain_text("Re-approve")
                expect(page.locator("#approve")).to_be_enabled()
                expect(page.locator("#message-draft-editor")).to_be_visible()
                expect(page.locator("#message-draft-subject")).to_have_value(
                    edited_subject
                )
                expect(page.locator("#message-draft-body")).to_have_value(edited_body)

                restored_status, restored_prompt = _request(
                    second,
                    method="GET",
                    path=f"/v1/candidate/runs/{run_id}/approval",
                )
                assert restored_status == "200 OK"
                assert restored_prompt["state_version"] == no_effect_prompt[
                    "state_version"
                ]
                assert restored_prompt["action_fingerprint"] == no_effect_prompt[
                    "action_fingerprint"
                ]
                assert restored_prompt["details"]["subject"] == edited_subject
                assert restored_prompt["details"]["body"] == edited_body

                for stale_prompt in (old_prompt, edited_prompt):
                    stale_status, stale_body = _request(
                        second,
                        method="POST",
                        path=f"/v1/candidate/runs/{run_id}/approval",
                        body={
                            "schema_version": 1,
                            "run_id": run_id,
                            "state_version": stale_prompt["state_version"],
                            "action_fingerprint": stale_prompt["action_fingerprint"],
                            "decision": "approve",
                        },
                    )
                    assert stale_status == "409 Conflict"
                    assert stale_body == {"error": "approval_conflict"}

                assert second_plan_calls == []
                assert _message_evidence(database_path) == before_restart

                page.locator("#approve").click()
                expect(page.locator("#action-title")).to_contain_text("Decision finished")
                page.locator("#status").click()
                expect(page.locator("#run-overview")).to_contain_text("complete")
                page.locator("#clear-session").click()
            finally:
                second_browser.close()
    finally:
        _stop_server(server, server_thread)
        if first is not None:
            first.close()
        if second is not None:
            second.close()

    assert run_id is not None
    assert operation_id is not None
    assert first_plan_calls == [(operation_id, 1)]
    assert second_plan_calls == [(operation_id, 2)]

    final_evidence = _message_evidence(database_path)
    intents, attempts, deliveries, operations, messages, provider_messages = final_evidence
    assert len(intents) == 1
    assert attempts == [
        (operation_id, 1, SandboxCommunicationOutcome.NO_EFFECT.value),
        (operation_id, 2, SandboxCommunicationOutcome.SUCCESS.value),
    ]
    assert len(deliveries) == 1
    delivery_operation_id, _fingerprint, message_id, action, replays = deliveries[0]
    assert (delivery_operation_id, action, replays) == (operation_id, "send", 0)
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
    assert provider_messages == [
        (
            message_id,
            MessageDirection.OUTBOUND.value,
            edited_subject,
            edited_body,
        )
    ]

    database = SQLiteDatabase(database_path)
    try:
        state = SQLiteCareerLoopRepository(database).get(run_id)
        assert state is not None
        assert state.phase is CareerLoopPhase.COMPLETE
        assert state.pending_human_action is None
        assert state.approved_human_action is None
    finally:
        database.close()
