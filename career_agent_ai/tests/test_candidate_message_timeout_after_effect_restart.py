from __future__ import annotations

from datetime import datetime, timezone
from threading import Thread
from wsgiref.simple_server import WSGIRequestHandler, make_server

import pytest

from career_agent_ai.application.career.autonomous_loop_models import (
    CareerLoopPhase,
    CareerLoopRequest,
)
from career_agent_ai.application.communication import MessageDirection
from career_agent_ai.application.communication.communication_adapter import (
    DeliveryEvidenceState,
)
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
    SQLiteSandboxCommunicationProvider,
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


def test_candidate_browser_recovers_timeout_after_effect_message_delivery_after_runtime_restart(
    tmp_path,
):
    """Reconcile one timed-out mailbox effect after a browser and runtime restart."""
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    from playwright.sync_api import expect

    database_path = str(tmp_path / "candidate-message-timeout-after-effect.sqlite")
    jobs = (
        Job.create(
            job_id="message-timeout-recovery-job",
            title="Logistics Coordinator",
            company=Company("message-timeout-recovery-company", "Sandbox Logistics"),
            location=Location("Germany", "Karlsruhe"),
            description="logistics coordination",
            created_at=NOW,
        ),
    )
    first_plan_calls = []
    second_plan_calls = []

    def timeout_after_effect(operation_id, attempt):
        first_plan_calls.append((operation_id, attempt))
        return SandboxCommunicationOutcome.TIMEOUT_AFTER_EFFECT

    def forbidden_second_plan(operation_id, attempt):
        second_plan_calls.append((operation_id, attempt))
        raise AssertionError("reconciliation must not invoke the mailbox send plan")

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

    first = build_runtime(timeout_after_effect)
    second = None
    server = None
    server_thread = None
    browser = None
    run_id = None
    operation_id = None
    try:
        started = first.start(
            request,
            run_id="candidate-message-timeout-after-effect",
        )
        assert started.phase is CareerLoopPhase.APPLICATION_APPROVAL
        run_id = started.run_id

        server = make_server("127.0.0.1", 0, first, handler_class=QuietHandler)
        port = server.server_port
        server_thread = Thread(target=server.serve_forever, daemon=True)
        server_thread.start()

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.goto(f"http://127.0.0.1:{port}/sandbox/candidate")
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
                page.locator("#approve").click()

                page.locator("#status").click()
                expect(page.locator("#run-overview")).to_contain_text("message reconciliation")
                expect(page.locator("#message-reconciliation-verified")).to_be_enabled()
                expect(page.locator("#confirm-delivered")).to_be_disabled()

                before_restart = _message_evidence(database_path)
                intents, attempts, deliveries, operations, messages, provider_messages = before_restart
                assert len(intents) == 1
                assert len(attempts) == 1
                operation_id, attempt_no, outcome = attempts[0]
                assert attempt_no == 1
                assert outcome == SandboxCommunicationOutcome.TIMEOUT_AFTER_EFFECT.value
                assert len(deliveries) == 1
                delivery_operation_id, fingerprint, message_id, action, replays = deliveries[0]
                assert delivery_operation_id == operation_id
                assert action == "send"
                assert replays == 0
                assert operations == [
                    ("application.submit", ExternalActionStatus.SUCCEEDED.value),
                    ("communication.send", ExternalActionStatus.RECONCILIATION_REQUIRED.value),
                ]
                assert messages == [(message_id, MessageDirection.DRAFT.value)]
                assert provider_messages == [(message_id, MessageDirection.OUTBOUND.value)]
                assert first_plan_calls == [(operation_id, 1)]

                page.locator("#clear-session").click()
                _stop_server(server, server_thread)
                server = None
                server_thread = None
                first.close()
                first = None

                evidence_database = SQLiteDatabase(database_path)
                try:
                    evidence = SQLiteSandboxCommunicationProvider(
                        evidence_database,
                        lambda _operation_id, _attempt: (_ for _ in ()).throw(
                            AssertionError("evidence lookup must not execute a delivery plan")
                        ),
                    ).verify_delivery(operation_id)
                finally:
                    evidence_database.close()
                assert evidence.state is DeliveryEvidenceState.PRESENT
                assert evidence.message is not None
                assert evidence.message.direction is MessageDirection.OUTBOUND
                assert _message_evidence(database_path) == before_restart

                second = build_runtime(forbidden_second_plan)
                server = make_server("127.0.0.1", port, second, handler_class=QuietHandler)
                server_thread = Thread(target=server.serve_forever, daemon=True)
                server_thread.start()
                page.reload(wait_until="domcontentloaded")
                expect(page.locator("#token")).to_have_value("")
                expect(page.locator("#run-id")).to_have_value("")
                page.locator("#token").fill("owner")
                page.locator("#run-id").fill(run_id)
                page.locator("#status").click()
                expect(page.locator("#run-overview")).to_contain_text("message reconciliation")
                expect(page.locator("#message-reconciliation-verified")).to_be_enabled()
                expect(page.locator("#confirm-delivered")).to_be_disabled()
                assert _message_evidence(database_path) == before_restart
                assert second_plan_calls == []

                page.locator("#message-reconciliation-verified").check()
                expect(page.locator("#confirm-delivered")).to_be_enabled()
                page.locator("#confirm-delivered").click()
                expect(page.locator("#message-reconciliation-state")).to_contain_text(
                    "Reconciliation finished"
                )
                page.locator("#status").click()
                expect(page.locator("#run-overview")).to_contain_text("complete")
                page.locator("#clear-session").click()
            finally:
                browser.close()
                browser = None
    finally:
        _stop_server(server, server_thread)
        if first is not None:
            first.close()
        if second is not None:
            second.close()

    assert run_id is not None
    assert operation_id is not None
    assert first_plan_calls == [(operation_id, 1)]
    assert second_plan_calls == []

    database = SQLiteDatabase(database_path)
    try:
        state = SQLiteCareerLoopRepository(database).get(run_id)
        assert state is not None and state.phase is CareerLoopPhase.COMPLETE
        operations = database.connection.execute(
            "SELECT action_type, status FROM external_action_operations ORDER BY action_type"
        ).fetchall()
        attempts = database.connection.execute(
            "SELECT operation_id, attempt_no, outcome "
            "FROM sandbox_communication_attempts ORDER BY operation_id, attempt_no"
        ).fetchall()
        deliveries = database.connection.execute(
            "SELECT operation_id, message_id, action, replays "
            "FROM sandbox_communication_deliveries ORDER BY operation_id"
        ).fetchall()
        messages = database.connection.execute(
            "SELECT message_id, direction FROM communication_messages ORDER BY message_id"
        ).fetchall()
    finally:
        database.close()

    assert operations == [
        ("application.submit", ExternalActionStatus.SUCCEEDED.value),
        ("communication.send", ExternalActionStatus.SUCCEEDED.value),
    ]
    assert attempts == [
        (operation_id, 1, SandboxCommunicationOutcome.TIMEOUT_AFTER_EFFECT.value)
    ]
    assert deliveries == [(operation_id, message_id, "send", 0)]
    assert messages == [(message_id, MessageDirection.OUTBOUND.value)]
