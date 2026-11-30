from __future__ import annotations

import json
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


def test_recovery_browser_discards_stale_cursor_after_older_application_becomes_eligible(tmp_path):
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    from playwright.sync_api import expect

    from career_agent_ai.application.jobs.candidate_employer_application_withdrawal_service import (
        CandidateEmployerApplicationWithdrawalService,
    )

    database_path = tmp_path / "candidate-withdrawal-stale-cursor.sqlite"
    _seed_application(database_path, with_submission=False)
    connection = sqlite3.connect(database_path)
    timestamp = "2026-11-30T12:00:00+00:00"
    try:
        connection.execute(
            """
            INSERT INTO job_applications (
                application_id, user_id, job_id, company_id, status, created_at,
                updated_at, version, serialization_version, job_title, job_skills_json
            ) VALUES ('application-000', ?, 'job-application-000', 'Sandbox GmbH',
                      'saved', ?, ?, 1, 1, 'Platform Engineer', '[]')
            """,
            (USER_ID, timestamp, timestamp),
        )
        for index in range(1, 27):
            application_id = f"application-{index:03d}"
            provider_submission_id = "provider-submission:" + application_id
            connection.execute(
                """
                INSERT INTO job_applications (
                    application_id, user_id, job_id, company_id, status, created_at,
                    updated_at, version, serialization_version, job_title, job_skills_json
                ) VALUES (?, ?, ?, ?, 'applied', ?, ?, 2, 1, ?, '[]')
                """,
                (application_id, USER_ID, "job-" + application_id, "Sandbox GmbH",
                 timestamp, timestamp, "Platform Engineer"),
            )
            connection.execute(
                """
                INSERT INTO external_action_operations (
                    operation_id, action_type, payload_json, status, result_json,
                    error, created_at, updated_at
                ) VALUES (?, 'application.submit', ?, 'succeeded', ?, NULL, ?, ?)
                """,
                ("submission:" + application_id,
                 json.dumps({"application_id": application_id}, separators=(",", ":")),
                 json.dumps({"provider_submission_id": provider_submission_id}, separators=(",", ":")),
                 timestamp, timestamp),
            )
            connection.execute(
                "INSERT INTO application_external_actions (application_id, operation_id) VALUES (?, ?)",
                (application_id, "submission:" + application_id),
            )
            withdrawal_id = CandidateEmployerApplicationWithdrawalService.operation_id_for(
                USER_ID, application_id
            )
            connection.execute(
                """
                INSERT INTO external_action_operations (
                    operation_id, action_type, payload_json, status, result_json,
                    error, created_at, updated_at
                ) VALUES (?, 'application.withdraw', ?, 'in_progress', NULL, NULL, ?, ?)
                """,
                (withdrawal_id,
                 json.dumps({"application_id": application_id,
                             "provider_submission_id": provider_submission_id},
                            separators=(",", ":")),
                 timestamp, timestamp),
            )
        connection.commit()
    finally:
        connection.close()

    provider_calls = []
    def forbidden_provider_call(*args):
        provider_calls.append(args)
        raise AssertionError("Read-only recovery pagination must never call the provider.")

    runtime, server, thread, url = _start_runtime(database_path, forbidden_provider_call)
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.goto(url)
                page.locator("#token").fill("valid")
                page.get_by_role("button", name="Load pending employer withdrawals").click()
                expect(page.locator("#withdrawal-recovery-items li")).to_have_count(25)
                expect(page.locator("#next-withdrawal-recoveries")).to_be_enabled()

                connection = sqlite3.connect(database_path)
                try:
                    connection.execute(
                        "UPDATE job_applications SET status = 'applied', version = version + 1, updated_at = ? WHERE application_id = 'application-000'",
                        (timestamp,),
                    )
                    provider_submission_id = "provider-submission:application-000"
                    connection.execute(
                        """
                        INSERT INTO external_action_operations (
                            operation_id, action_type, payload_json, status, result_json,
                            error, created_at, updated_at
                        ) VALUES ('submission:application-000', 'application.submit', ?,
                                  'succeeded', ?, NULL, ?, ?)
                        """,
                        (json.dumps({"application_id": "application-000"}, separators=(",", ":")),
                         json.dumps({"provider_submission_id": provider_submission_id}, separators=(",", ":")),
                         timestamp, timestamp),
                    )
                    connection.execute(
                        "INSERT INTO application_external_actions (application_id, operation_id) VALUES ('application-000', 'submission:application-000')"
                    )
                    withdrawal_id = CandidateEmployerApplicationWithdrawalService.operation_id_for(
                        USER_ID, "application-000"
                    )
                    connection.execute(
                        """
                        INSERT INTO external_action_operations (
                            operation_id, action_type, payload_json, status, result_json,
                            error, created_at, updated_at
                        ) VALUES (?, 'application.withdraw', ?, 'in_progress', NULL, NULL, ?, ?)
                        """,
                        (withdrawal_id,
                         json.dumps({"application_id": "application-000",
                                     "provider_submission_id": provider_submission_id},
                                    separators=(",", ":")),
                         timestamp, timestamp),
                    )
                    connection.commit()
                finally:
                    connection.close()

                page.get_by_role("button", name="Next withdrawal recovery page").click()
                expect(page.locator("#withdrawal-recovery-items")).to_be_empty()
                expect(page.locator("#withdrawal-recovery-state")).to_contain_text(
                    "The recovery list changed while paging."
                )
                expect(page.locator("#next-withdrawal-recoveries")).to_be_disabled()
                page.get_by_role("button", name="Load pending employer withdrawals").click()
                expect(page.locator("#withdrawal-recovery-items li")).to_have_count(25)
                expect(page.locator("#withdrawal-recovery-items")).to_contain_text(
                    "application-000 — applied"
                )
                assert provider_calls == []
            finally:
                browser.close()
    finally:
        _stop_runtime(runtime, server, thread)
