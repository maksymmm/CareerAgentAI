from __future__ import annotations

from datetime import datetime, timezone
from threading import Thread
from wsgiref.simple_server import WSGIRequestHandler, make_server

import pytest

from career_agent_ai.application.career import HumanActionRequiredError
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


def _message_evidence(path):
    database = SQLiteDatabase.open_read_only(str(path))
    try:
        intents = database.connection.execute(
            "SELECT operation_id, fingerprint FROM sandbox_communication_intents "
            "ORDER BY operation_id"
        ).fetchall()
        attempts = database.connection.execute(
            "SELECT operation_id, attempt_no, outcome "
            "FROM sandbox_communication_attempts ORDER BY operation_id, attempt_no"
        ).fetchall()
        deliveries = database.connection.execute(
            "SELECT operation_id, fingerprint, message_id, action, replays "
            "FROM sandbox_communication_deliveries ORDER BY operation_id"
        ).fetchall()
        operations = database.connection.execute(
            "SELECT action_type, status FROM external_action_operations ORDER BY action_type"
        ).fetchall()
        messages = database.connection.execute(
            "SELECT message_id, direction FROM communication_messages ORDER BY message_id"
        ).fetchall()
        provider_messages = database.connection.execute(
            "SELECT message_id, direction FROM sandbox_communication_messages ORDER BY message_id"
        ).fetchall()
        return intents, attempts, deliveries, operations, messages, provider_messages
    finally:
        database.close()


def test_candidate_mailbox_no_effect_requires_fresh_approval_after_runtime_restart(
    tmp_path,
):
    """A confirmed no-effect send cannot be retried by status, prompt, or continue."""
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    from playwright.sync_api import expect

    database_path = str(tmp_path / "candidate-message-no-effect-reapproval.sqlite")
    jobs = (
        Job.create(
            job_id="message-no-effect-reapproval-job",
            title="Logistics Coordinator",
            company=Company("message-no-effect-reapproval-company", "Sandbox Logistics"),
            location=Location("Germany", "Karlsruhe"),
            description="logistics coordination",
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
            raise AssertionError("the restarted runtime must only execute the explicitly approved retry")
        return SandboxCommunicationOutcome.SUCCESS

    def build_runtime(plan):
        return RuntimeCandidateApp(
            database_path=database_path,
            jobs=jobs,
            resolve_bearer=lambda token: "candidate-1" if token == "owner" else None,
            sandbox_communication_outcome_plan=plan,
        )

    request = CareerLoopRequest(
        user_id="candidate-1",
        keyword="logistics",
        candidate_profile="Experienced logistics professional.",
        location="Karlsruhe",
        sender="candidate@example.test",
        recipient="recruiter@example.test",
        message_subject="Logistics coordinator application",
        message_body="Hello, I would like to discuss this opportunity.",
    )

    first = build_runtime(first_no_effect_plan)
    second = None
    server = None
    server_thread = None
    run_id = None
    operation_id = None
    before_restart = None
    try:
        started = first.start(
            request,
            run_id="candidate-message-no-effect-reapproval",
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

                page.locator("#status").click()
                expect(page.locator("#run-overview")).to_contain_text("message approval")
                page.locator("#prompt").click()
                expect(page.locator("#action-title")).to_contain_text("message")
                expect(page.locator("#approve")).to_be_enabled()

                # Simulate the crash window where the provider's durable NO_EFFECT
                # result commits but the candidate-loop reapproval snapshot cannot.
                database = SQLiteDatabase(database_path)
                try:
                    database.connection.execute(
                        """
                        CREATE TRIGGER reject_message_reapproval_transition
                        BEFORE UPDATE ON autonomous_career_loops
                        WHEN OLD.phase = 'message_send'
                         AND NEW.phase = 'message_approval'
                        BEGIN
                            SELECT RAISE(ABORT, 'injected reapproval snapshot failure');
                        END
                        """
                    )
                    database.connection.commit()
                finally:
                    database.close()

                page.locator("#approve").click()

                before_restart = _message_evidence(database_path)
                intents, attempts, deliveries, operations, messages, provider_messages = before_restart
                assert len(intents) == 1
                operation_id, attempt_no, outcome = attempts[0]
                assert (attempt_no, outcome) == (
                    1,
                    SandboxCommunicationOutcome.NO_EFFECT.value,
                )
                assert len(deliveries) == 0
                assert operations == [
                    ("application.submit", ExternalActionStatus.SUCCEEDED.value),
                    ("communication.send", ExternalActionStatus.FAILED.value),
                ]
                assert len(messages) == 1
                message_id, direction = messages[0]
                assert direction == MessageDirection.DRAFT.value
                assert provider_messages == [(message_id, MessageDirection.DRAFT.value)]
                assert first_plan_calls == [(operation_id, 1)]
                assert second_plan_calls == []

                database = SQLiteDatabase(database_path)
                try:
                    stale_state = SQLiteCareerLoopRepository(database).get(run_id)
                    assert stale_state is not None
                    assert stale_state.phase is CareerLoopPhase.MESSAGE_SEND
                    assert stale_state.pending_human_action is None
                    assert stale_state.approved_human_action is not None
                finally:
                    database.close()

                page.locator("#clear-session").click()
            finally:
                first_browser.close()

        _stop_server(server, server_thread)
        server = None
        server_thread = None
        first.close()
        first = None

        # Drop the injected write failure. continue_run must detect the durable
        # failed send, revoke the stale approval and persist a fresh approval prompt
        # instead of replaying the provider call.
        database = SQLiteDatabase(database_path)
        try:
            database.connection.execute(
                "DROP TRIGGER reject_message_reapproval_transition"
            )
            database.connection.commit()
        finally:
            database.close()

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
                page.locator("#token").fill("owner")
                page.locator("#run-id").fill(run_id)

                page.locator("#status").click()
                expect(page.locator("#run-overview")).to_contain_text("message send")
                page.locator("#continue").click()

                # The authenticated recovery endpoint repairs the stale
                # message_send snapshot into a fresh approval boundary.
                page.locator("#status").click()
                expect(page.locator("#run-overview")).to_contain_text("message approval")
                page.locator("#prompt").click()
                expect(page.locator("#action-title")).to_contain_text("Re-approve")
                expect(page.locator("#approve")).to_be_enabled()
                assert second_plan_calls == []
                assert _message_evidence(database_path) == before_restart

                database = SQLiteDatabase(database_path)
                try:
                    recovered_state = SQLiteCareerLoopRepository(database).get(run_id)
                    assert recovered_state is not None
                    assert recovered_state.phase is CareerLoopPhase.MESSAGE_APPROVAL
                    assert recovered_state.pending_human_action is not None
                    assert recovered_state.pending_human_action.kind.value == "approve_message"
                    assert recovered_state.approved_human_action is None
                finally:
                    database.close()

                # Only this fresh, prompt-bound approval may reopen the failed
                # operation and advance the sandbox provider to attempt two.
                page.locator("#approve").click()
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
    assert messages == [(message_id, MessageDirection.OUTBOUND.value)]
    assert provider_messages == [(message_id, MessageDirection.OUTBOUND.value)]

    database = SQLiteDatabase.open_read_only(database_path)
    try:
        state = SQLiteCareerLoopRepository(database).get(run_id)
        assert state is not None
        assert state.phase is CareerLoopPhase.COMPLETE
        assert state.pending_human_action is None
        assert state.approved_human_action is None
    finally:
        database.close()
