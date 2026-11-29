"""Chromium recovery for employer withdrawal across no-effect and tracker-write failures."""

from __future__ import annotations

import sqlite3
from threading import Thread
from wsgiref.simple_server import WSGIRequestHandler, make_server

import pytest

from career_agent_ai.application.external_actions import ExternalActionStatus
from career_agent_ai.application.jobs.job_application_status import JobApplicationStatus
from career_agent_ai.application.storage.sqlite_sandbox_withdrawal_provider import (
    SandboxApplicationWithdrawalOutcome,
)
from career_agent_ai.tests.test_candidate_employer_withdrawal_workflow import (
    APPLICATION_ID,
    USER_ID,
    _app,
    _inspect,
    _seed_application,
)


class QuietHandler(WSGIRequestHandler):
    """Suppress request logs from the loopback-only browser test servers."""

    def log_message(self, format, *args):
        pass


def _start_runtime(path, outcome_plan):
    """Start one isolated candidate runtime and its authenticated loopback listener."""
    runtime = _app(path, outcome_plan)
    server = make_server("127.0.0.1", 0, runtime, handler_class=QuietHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return runtime, server, thread, f"http://127.0.0.1:{server.server_port}/sandbox/candidate"


def _stop_runtime(runtime, server, thread):
    """Stop the listener before closing its runtime."""
    server.shutdown()
    thread.join(timeout=10)
    assert not thread.is_alive()
    server.server_close()
    runtime.close()


def _load_application(page, url, expect):
    """Load one owner-scoped application detail in a new browser session."""
    page.goto(url)
    page.locator("#token").fill("valid")
    page.get_by_role("button", name="Load my applications").click()
    expect(page.locator("#applications-state")).to_contain_text(
        "1 application on this page."
    )
    page.get_by_role(
        "button", name=f"View application 1: {APPLICATION_ID}"
    ).click()
    expect(page.locator("#application-detail-state")).to_have_text(
        "Read-only application detail."
    )
    expect(page.locator("#application-detail")).to_contain_text(
        '"state_version": 2'
    )
    expect(page.locator("#application-detail")).to_contain_text(
        '"status": "applied"'
    )


def test_browser_requires_fresh_approval_after_no_effect_and_recovers_committed_withdrawal_after_tracker_write_failure(
    tmp_path,
):
    """Retry a confirmed no-effect only after restart, then recover a committed effect without replay."""
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    from playwright.sync_api import expect

    database_path = tmp_path / "candidate-withdrawal-browser-recovery.sqlite"
    _seed_application(database_path)
    from career_agent_ai.application.jobs.candidate_employer_application_withdrawal_service import (
        CandidateEmployerApplicationWithdrawalService,
    )

    operation_id = CandidateEmployerApplicationWithdrawalService.operation_id_for(
        USER_ID, APPLICATION_ID
    )
    plan_calls = []
    outcomes = {
        1: SandboxApplicationWithdrawalOutcome.NO_EFFECT,
        2: SandboxApplicationWithdrawalOutcome.TIMEOUT_AFTER_EFFECT,
    }

    def outcome_plan(received_operation_id, attempt_no):
        plan_calls.append((received_operation_id, attempt_no))
        if attempt_no not in outcomes:
            raise AssertionError(
                "A recovered successful withdrawal must not invoke another provider attempt."
            )
        return outcomes[attempt_no]

    with sync_playwright() as playwright:
        # First explicit approval records a confirmed no-effect. The UI must clear
        # the old approval and require a new read and checkbox after restart.
        runtime, server, thread, url = _start_runtime(database_path, outcome_plan)
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            _load_application(page, url, expect)
            expect(page.locator("#confirm-employer-withdrawal")).to_be_enabled()
            expect(page.locator("#confirm-employer-withdrawal")).not_to_be_checked()
            expect(page.locator("#withdraw-employer")).to_be_disabled()
            page.locator("#confirm-employer-withdrawal").check()
            page.locator("#withdraw-employer").click()
            expect(page.locator("#applications-state")).to_have_text(
                "Withdrawal was not confirmed. Reload the application list and review the current version."
            )
            expect(page.locator("#owned-applications")).to_be_empty()
            expect(page.locator("#withdraw-employer")).to_be_disabled()
        finally:
            browser.close()
            _stop_runtime(runtime, server, thread)

        attempts, effects, operation, application = _inspect(
            database_path, operation_id
        )
        assert attempts == (SandboxApplicationWithdrawalOutcome.NO_EFFECT,)
        assert effects == ()
        assert operation is not None
        assert operation.status is ExternalActionStatus.FAILED
        assert application is not None
        assert application.status is JobApplicationStatus.APPLIED
        assert application.version == 2
        assert plan_calls == [(operation_id, 1)]

        # The second attempt commits the provider effect but an injected local
        # tracker-write failure prevents the application projection from advancing.
        connection = sqlite3.connect(database_path)
        try:
            connection.execute(
                """
                CREATE TRIGGER reject_withdrawn_tracker_transition
                BEFORE UPDATE ON job_applications
                WHEN NEW.application_id = 'application-1'
                 AND NEW.status = 'withdrawn'
                BEGIN
                    SELECT RAISE(ABORT, 'injected tracker persistence failure');
                END
                """
            )
            connection.commit()
        finally:
            connection.close()

        runtime, server, thread, url = _start_runtime(database_path, outcome_plan)
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            _load_application(page, url, expect)
            expect(page.locator("#confirm-employer-withdrawal")).not_to_be_checked()
            expect(page.locator("#withdraw-employer")).to_be_disabled()
            page.locator("#confirm-employer-withdrawal").check()
            page.locator("#withdraw-employer").click()
            expect(page.locator("#applications-state")).to_contain_text(
                "Withdrawal was not confirmed."
            )
            expect(page.locator("#owned-applications")).to_be_empty()
        finally:
            browser.close()
            _stop_runtime(runtime, server, thread)

        attempts, effects, operation, application = _inspect(
            database_path, operation_id
        )
        assert attempts == (
            SandboxApplicationWithdrawalOutcome.NO_EFFECT,
            SandboxApplicationWithdrawalOutcome.TIMEOUT_AFTER_EFFECT,
        )
        assert len(effects) == 1
        assert effects[0].replays == 0
        assert operation is not None
        assert operation.status is ExternalActionStatus.SUCCEEDED
        assert application is not None
        assert application.status is JobApplicationStatus.APPLIED
        assert application.version == 2
        assert plan_calls == [(operation_id, 1), (operation_id, 2)]

        connection = sqlite3.connect(database_path)
        try:
            connection.execute("DROP TRIGGER reject_withdrawn_tracker_transition")
            connection.commit()
        finally:
            connection.close()

        # A third runtime/browser observes the still-applied tracker state. Fresh
        # explicit approval reuses the already-succeeded operation and its exact
        # provider evidence; the provider plan deliberately rejects attempt three.
        runtime, server, thread, url = _start_runtime(database_path, outcome_plan)
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            _load_application(page, url, expect)
            expect(page.locator("#confirm-employer-withdrawal")).not_to_be_checked()
            expect(page.locator("#withdraw-employer")).to_be_disabled()
            page.locator("#confirm-employer-withdrawal").check()
            page.locator("#withdraw-employer").click()
            expect(page.locator("#applications-state")).to_contain_text(
                "Employer-side withdrawal confirmed by the sandbox provider."
            )
            expect(page.locator("#owned-applications")).to_contain_text("withdrawn")
            page.get_by_role(
                "button", name=f"View application 1: {APPLICATION_ID}"
            ).click()
            expect(page.locator("#application-detail")).to_contain_text(
                '"status": "withdrawn"'
            )
            expect(page.locator("#application-detail")).to_contain_text(
                '"state_version": 3'
            )
            expect(page.locator("#confirm-employer-withdrawal")).to_be_disabled()
            expect(page.locator("#withdraw-employer")).to_be_disabled()
        finally:
            browser.close()
            _stop_runtime(runtime, server, thread)

    attempts, effects, operation, application = _inspect(database_path, operation_id)
    assert attempts == (
        SandboxApplicationWithdrawalOutcome.NO_EFFECT,
        SandboxApplicationWithdrawalOutcome.TIMEOUT_AFTER_EFFECT,
    )
    assert len(effects) == 1
    assert effects[0].replays == 0
    assert operation is not None
    assert operation.status is ExternalActionStatus.SUCCEEDED
    assert application is not None
    assert application.status is JobApplicationStatus.WITHDRAWN
    assert application.version == 3
    assert plan_calls == [(operation_id, 1), (operation_id, 2)]
