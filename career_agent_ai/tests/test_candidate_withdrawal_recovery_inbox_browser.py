from __future__ import annotations

import sqlite3

import pytest

from career_agent_ai.application.external_actions import ExternalActionStatus
from career_agent_ai.application.jobs.job_application_status import JobApplicationStatus
from career_agent_ai.application.storage.sqlite_sandbox_withdrawal_provider import (
    SandboxApplicationWithdrawalOutcome,
)
from career_agent_ai.tests.test_candidate_employer_withdrawal_browser_recovery import (
    APPLICATION_ID,
    USER_ID,
    _inspect,
    _load_application,
    _seed_application,
    _start_runtime,
    _stop_runtime,
)


def test_withdrawal_recovery_inbox_reloads_owned_application_and_requires_fresh_approval(tmp_path):
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    from playwright.sync_api import expect

    database_path = tmp_path / "candidate-withdrawal-recovery-inbox.sqlite"
    _seed_application(database_path)
    from career_agent_ai.application.jobs.candidate_employer_application_withdrawal_service import (
        CandidateEmployerApplicationWithdrawalService,
    )

    operation_id = CandidateEmployerApplicationWithdrawalService.operation_id_for(
        USER_ID, APPLICATION_ID
    )
    plan_calls = []

    def outcome_plan(received_operation_id, attempt_no):
        plan_calls.append((received_operation_id, attempt_no))
        if attempt_no != 1:
            raise AssertionError("Recovery inbox selection must never start a provider attempt.")
        return SandboxApplicationWithdrawalOutcome.TIMEOUT_AFTER_EFFECT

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

    with sync_playwright() as playwright:
        # First runtime records one provider effect, but the injected tracker write
        # failure leaves the application in its source state.
        runtime, server, thread, url = _start_runtime(database_path, outcome_plan)
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            _load_application(page, url, expect)
            page.locator("#confirm-employer-withdrawal").check()
            page.locator("#withdraw-employer").click()
            expect(page.locator("#application-detail-state")).to_contain_text(
                "Employer-side withdrawal was not confirmed."
            )
        finally:
            browser.close()
            _stop_runtime(runtime, server, thread)

        attempts, effects, operation, application = _inspect(database_path, operation_id)
        assert attempts == (SandboxApplicationWithdrawalOutcome.TIMEOUT_AFTER_EFFECT,)
        assert len(effects) == 1
        assert effects[0].replays == 0
        assert operation is not None and operation.status is ExternalActionStatus.SUCCEEDED
        assert application is not None and application.status is JobApplicationStatus.APPLIED
        assert application.version == 2

        connection = sqlite3.connect(database_path)
        try:
            connection.execute("DROP TRIGGER reject_withdrawn_tracker_transition")
            connection.commit()
        finally:
            connection.close()

        # A fresh browser/runtime discovers the ambiguous local tracker state.
        # Discovery and selection are read-only; the checkbox starts unchecked.
        runtime, server, thread, url = _start_runtime(database_path, outcome_plan)
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto(url)
            page.locator("#token").fill("valid")
            page.get_by_role("button", name="Load pending employer withdrawals").click()
            expect(page.locator("#withdrawal-recovery-state")).to_contain_text(
                "1 withdrawal recovery on this page."
            )
            expect(page.locator("#withdrawal-recovery-items")).to_contain_text(
                "application-1 — applied — operation succeeded — version 2"
            )
            page.get_by_role("button", name="Review employer withdrawal for application-1").click()
            expect(page.locator("#application-detail-state")).to_have_text(
                "Read-only application detail."
            )
            expect(page.locator("#application-detail")).to_contain_text('"state_version": 2')
            expect(page.locator("#confirm-employer-withdrawal")).not_to_be_checked()
            assert plan_calls == [(operation_id, 1)]

            page.locator("#confirm-employer-withdrawal").check()
            page.locator("#withdraw-employer").click()
            expect(page.locator("#applications-state")).to_contain_text(
                "Employer-side withdrawal confirmed by the sandbox provider."
            )
            page.get_by_role("button", name="Load pending employer withdrawals").click()
            expect(page.locator("#withdrawal-recovery-items")).to_be_empty()
            expect(page.locator("#withdrawal-recovery-state")).to_contain_text(
                "0 withdrawal recoveries on this page."
            )
        finally:
            browser.close()
            _stop_runtime(runtime, server, thread)

    attempts, effects, operation, application = _inspect(database_path, operation_id)
    assert attempts == (SandboxApplicationWithdrawalOutcome.TIMEOUT_AFTER_EFFECT,)
    assert len(effects) == 1
    assert effects[0].replays == 0
    assert operation is not None and operation.status is ExternalActionStatus.SUCCEEDED
    assert application is not None and application.status is JobApplicationStatus.WITHDRAWN
    assert application.version == 3
    assert plan_calls == [(operation_id, 1)]
