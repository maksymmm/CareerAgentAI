from __future__ import annotations

from datetime import datetime, timezone
from threading import Thread
from wsgiref.simple_server import WSGIRequestHandler, make_server

import pytest

from career_agent_ai.application.career.application_submission import EvidenceState
from career_agent_ai.application.career.autonomous_loop_models import (
    CareerLoopPhase,
    CareerLoopRequest,
)
from career_agent_ai.application.external_actions import ExternalActionStatus
from career_agent_ai.application.jobs.company import Company
from career_agent_ai.application.jobs.job import Job
from career_agent_ai.application.jobs.job_application_status import JobApplicationStatus
from career_agent_ai.application.jobs.location import Location
from career_agent_ai.application.runtime.composition import RuntimeCandidateApp
from career_agent_ai.application.storage.sqlite_career_loop_repository import (
    SQLiteCareerLoopRepository,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_job_application_repository import (
    SQLiteJobApplicationRepository,
)
from career_agent_ai.application.storage.sqlite_sandbox_submission_provider import (
    SandboxOutcome,
    SQLiteSandboxSubmissionProvider,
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


def _submission_snapshot(path):
    database = SQLiteDatabase.open_read_only(str(path))
    try:
        intents = database.connection.execute(
            "SELECT idempotency_key, fingerprint FROM sandbox_submission_intents "
            "ORDER BY idempotency_key"
        ).fetchall()
        attempts = database.connection.execute(
            "SELECT idempotency_key, attempt_no, outcome "
            "FROM sandbox_submission_attempts ORDER BY idempotency_key, attempt_no"
        ).fetchall()
        ledger = database.connection.execute(
            "SELECT idempotency_key, fingerprint, job_id, application_id, "
            "artifact_sha256, candidate_snapshot_sha256, provider_submission_id, replays "
            "FROM sandbox_submission_ledger ORDER BY idempotency_key"
        ).fetchall()
        operations = database.connection.execute(
            "SELECT action_type, status FROM external_action_operations ORDER BY action_type"
        ).fetchall()
        return intents, attempts, ledger, operations
    finally:
        database.close()


def _load_state(path, run_id):
    database = SQLiteDatabase(str(path))
    try:
        return SQLiteCareerLoopRepository(database).get(run_id)
    finally:
        database.close()


def test_candidate_browser_recovers_timeout_after_effect_application_submission_after_runtime_restart(
    tmp_path,
):
    """Reconcile one timed-out application effect after a browser/runtime restart."""
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    from playwright.sync_api import expect

    database_path = str(tmp_path / "candidate-application-timeout-after-effect.sqlite")
    jobs = (
        Job.create(
            job_id="application-timeout-recovery-job",
            title="Logistics Coordinator",
            company=Company(
                "application-timeout-recovery-company", "Sandbox Logistics"
            ),
            location=Location("Germany", "Karlsruhe"),
            description="logistics coordination",
            created_at=NOW,
        ),
    )
    first_plan_calls = []
    second_plan_calls = []
    evidence_plan_calls = []

    def timeout_after_effect(operation_id, attempt):
        first_plan_calls.append((operation_id, attempt))
        return SandboxOutcome.TIMEOUT_AFTER_EFFECT

    def forbidden_second_plan(operation_id, attempt):
        second_plan_calls.append((operation_id, attempt))
        raise AssertionError("reconciliation must not invoke the submission plan")

    def forbidden_evidence_plan(operation_id, attempt):
        evidence_plan_calls.append((operation_id, attempt))
        raise AssertionError("provider evidence lookup must not execute a submission plan")

    def build_runtime(plan):
        return RuntimeCandidateApp(
            database_path=database_path,
            jobs=jobs,
            resolve_bearer=lambda token: "candidate-1" if token == "owner" else None,
            sandbox_outcome_plan=plan,
        )

    request = CareerLoopRequest(
        user_id="candidate-1",
        keyword="logistics",
        candidate_profile="Experienced logistics professional.",
        location="Karlsruhe",
    )

    first = build_runtime(timeout_after_effect)
    second = None
    server = None
    server_thread = None
    run_id = None
    operation_id = None
    application_id = None
    port = None

    try:
        started = first.start(
            request,
            run_id="candidate-application-timeout-after-effect",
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
                expect(page.locator("#run-overview")).to_contain_text(
                    "application approval"
                )
                page.locator("#prompt").click()
                expect(page.locator("#action-title")).to_contain_text(
                    "Approve job application submission"
                )
                expect(page.locator("#approve")).to_be_enabled()
                page.locator("#approve").click()
                expect(page.locator("#action-title")).to_contain_text(
                    "Decision finished"
                )

                page.locator("#status").click()
                expect(page.locator("#run-overview")).to_contain_text(
                    "application reconciliation"
                )
                expect(
                    page.locator("#application-reconciliation-verified")
                ).to_be_enabled()
                expect(page.locator("#provider-submission-id")).to_be_enabled()
                expect(page.locator("#confirm-submitted")).to_be_disabled()
                expect(page.locator("#confirm-not-submitted")).to_be_disabled()

                before_restart = _submission_snapshot(database_path)
                state = _load_state(database_path, run_id)
                assert state is not None
                assert state.phase is CareerLoopPhase.APPLICATION_RECONCILIATION
                assert state.pending_human_action is not None
                operation_id = state.pending_human_action.details["operation_id"]
                application_id = state.application_id
                assert isinstance(operation_id, str) and operation_id
                assert isinstance(application_id, str) and application_id

                intents, attempts, ledger, operations = before_restart
                assert len(intents) == 1
                assert len(attempts) == 1
                assert attempts == [
                    (
                        operation_id,
                        1,
                        SandboxOutcome.TIMEOUT_AFTER_EFFECT.value,
                    )
                ]
                assert len(ledger) == 1
                (
                    ledger_operation_id,
                    fingerprint,
                    job_id,
                    ledger_application_id,
                    artifact_digest,
                    candidate_digest,
                    provider_submission_id,
                    replays,
                ) = ledger[0]
                assert ledger_operation_id == operation_id
                assert ledger_application_id == application_id
                assert job_id == state.selected_job_id
                assert artifact_digest == state.application_artifact_sha256
                assert candidate_digest == state.selected_job_snapshot_sha256
                assert provider_submission_id == f"fake:{application_id}"
                assert replays == 0
                assert operations == [
                    (
                        "application.submit",
                        ExternalActionStatus.RECONCILIATION_REQUIRED.value,
                    )
                ]
                assert first_plan_calls == [(operation_id, 1)]

                page.locator("#clear-session").click()
                _stop_server(server, server_thread)
                server = None
                server_thread = None
                first.close()
                first = None

                evidence_database = SQLiteDatabase(database_path)
                try:
                    evidence = SQLiteSandboxSubmissionProvider(
                        evidence_database, forbidden_evidence_plan
                    ).verify_submission(operation_id)
                finally:
                    evidence_database.close()

                assert evidence.state is EvidenceState.PRESENT
                assert evidence.job_id == job_id
                assert evidence.application_id == application_id
                assert evidence.provider_submission_id == provider_submission_id
                assert evidence.artifact_sha256 == artifact_digest
                assert evidence.candidate_snapshot_sha256 == candidate_digest
                assert evidence_plan_calls == []
                assert _submission_snapshot(database_path) == before_restart

                second = build_runtime(forbidden_second_plan)
                server = make_server(
                    "127.0.0.1", port, second, handler_class=QuietHandler
                )
                server_thread = Thread(target=server.serve_forever, daemon=True)
                server_thread.start()

                page.reload(wait_until="domcontentloaded")
                expect(page.locator("#token")).to_have_value("")
                expect(page.locator("#run-id")).to_have_value("")
                page.locator("#token").fill("owner")
                page.locator("#run-id").fill(run_id)
                page.locator("#status").click()
                expect(page.locator("#run-overview")).to_contain_text(
                    "application reconciliation"
                )
                expect(
                    page.locator("#application-reconciliation-verified")
                ).to_be_enabled()
                expect(page.locator("#provider-submission-id")).to_be_enabled()
                expect(page.locator("#confirm-submitted")).to_be_disabled()

                # A provider ID from another application is not evidence for this intent.
                page.locator("#provider-submission-id").fill(
                    "fake:foreign-application"
                )
                page.locator("#application-reconciliation-verified").check()
                expect(page.locator("#confirm-submitted")).to_be_enabled()
                page.locator("#confirm-submitted").click()

                # Rejected evidence must invalidate the attestation and leave every
                # provider and external-action record unchanged.
                expect(
                    page.locator("#application-reconciliation-verified")
                ).to_be_disabled()
                expect(page.locator("#provider-submission-id")).to_be_disabled()
                expect(page.locator("#confirm-submitted")).to_be_disabled()
                assert _submission_snapshot(database_path) == before_restart
                state_after_rejection = _load_state(database_path, run_id)
                assert state_after_rejection is not None
                assert (
                    state_after_rejection.phase
                    is CareerLoopPhase.APPLICATION_RECONCILIATION
                )
                assert state_after_rejection.version == state.version
                assert second_plan_calls == []

                # A fresh owner-scoped status read re-enables a new, version-bound
                # attestation. Only the exact provider ID can complete reconciliation.
                page.locator("#status").click()
                expect(
                    page.locator("#application-reconciliation-verified")
                ).to_be_enabled()
                page.locator("#provider-submission-id").fill(provider_submission_id)
                page.locator("#application-reconciliation-verified").check()
                expect(page.locator("#confirm-submitted")).to_be_enabled()
                page.locator("#confirm-submitted").click()
                expect(page.locator("#reconciliation-state")).to_contain_text(
                    "Reconciliation finished"
                )
                page.locator("#status").click()
                expect(page.locator("#run-overview")).to_contain_text("complete")
                page.locator("#clear-session").click()
            finally:
                browser.close()
    finally:
        _stop_server(server, server_thread)
        if first is not None:
            first.close()
        if second is not None:
            second.close()

    assert run_id is not None
    assert operation_id is not None
    assert application_id is not None
    assert first_plan_calls == [(operation_id, 1)]
    assert second_plan_calls == []
    assert evidence_plan_calls == []

    database = SQLiteDatabase(database_path)
    try:
        state = SQLiteCareerLoopRepository(database).get(run_id)
        application = SQLiteJobApplicationRepository(database).get(application_id)
        assert state is not None and state.phase is CareerLoopPhase.COMPLETE
        assert state.pending_human_action is None
        assert application is not None
        assert application.status is JobApplicationStatus.APPLIED
        assert operation_id in application.external_action_operation_ids

        operations = database.connection.execute(
            "SELECT action_type, status FROM external_action_operations ORDER BY action_type"
        ).fetchall()
        attempts = database.connection.execute(
            "SELECT idempotency_key, attempt_no, outcome "
            "FROM sandbox_submission_attempts ORDER BY idempotency_key, attempt_no"
        ).fetchall()
        ledger = database.connection.execute(
            "SELECT idempotency_key, application_id, provider_submission_id, replays "
            "FROM sandbox_submission_ledger ORDER BY idempotency_key"
        ).fetchall()
    finally:
        database.close()

    assert operations == [
        ("application.submit", ExternalActionStatus.SUCCEEDED.value)
    ]
    assert attempts == [
        (
            operation_id,
            1,
            SandboxOutcome.TIMEOUT_AFTER_EFFECT.value,
        )
    ]
    assert ledger == [
        (operation_id, application_id, provider_submission_id, 0)
    ]
