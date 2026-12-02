from __future__ import annotations

import json
from datetime import datetime, timezone
from io import BytesIO

import pytest

from career_agent_ai.application.career.application_submission import (
    ApplicationSubmissionService,
    EvidenceState,
    FakeApplicationSubmissionAdapter,
    ReconciliationEvidenceError,
    SubmissionEvidence,
)
from career_agent_ai.application.career.autonomous_loop_models import CareerLoopPhase
from career_agent_ai.application.external_actions.external_action_operation import (
    ExternalActionOperation,
    ExternalActionStatus,
)
from career_agent_ai.application.external_actions.external_action_service import (
    ExternalActionService,
)
from career_agent_ai.application.jobs.company import Company
from career_agent_ai.application.jobs.job import Job
from career_agent_ai.application.jobs.job_application import JobApplication
from career_agent_ai.application.jobs.job_application_repository import (
    ApplicationConflictError,
)
from career_agent_ai.application.jobs.job_application_status import JobApplicationStatus
from career_agent_ai.application.jobs.location import Location
from career_agent_ai.application.runtime import build_candidate_sandbox_app_from_env
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_external_action_repository import (
    SQLiteExternalActionOperationRepository,
)
from career_agent_ai.application.storage.sqlite_job_application_repository import (
    SQLiteJobApplicationRepository,
)
from career_agent_ai.application.storage.sqlite_sandbox_submission_provider import (
    SandboxOutcome,
)


_NOW = datetime(2026, 9, 28, 12, 0, tzinfo=timezone.utc)


def _call(app, path: str, *, method: str = "GET", token: str = "owner", body=None):
    encoded = b"" if body is None else json.dumps(body).encode("utf-8")
    statuses = []
    response = app(
        {
            "REQUEST_METHOD": method,
            "PATH_INFO": path,
            "HTTP_AUTHORIZATION": f"Bearer {token}",
            "CONTENT_TYPE": "application/json",
            "CONTENT_LENGTH": str(len(encoded)),
            "wsgi.input": BytesIO(encoded),
        },
        lambda status, headers: statuses.append(status),
    )
    return statuses[0], json.loads(b"".join(response))


def _job() -> Job:
    return Job.create(
        job_id="retry-approval-job",
        title="Logistics Coordinator",
        company=Company("retry-approval-company", "Sandbox Logistics"),
        location=Location("Germany", "Karlsruhe"),
        description="logistics coordination",
        created_at=_NOW,
    )


def test_confirmed_absence_requires_fresh_candidate_approval_before_retry(tmp_path):
    """A no-effect reconciliation returns to a new approval gate, not auto-submit."""
    database_path = str(tmp_path / "fresh-retry-approval.sqlite")
    app = build_candidate_sandbox_app_from_env(
        resolve_bearer=lambda token: "candidate-1" if token == "owner" else None,
        jobs=(_job(),),
        environ={
            "CAREER_AGENT_DB_PATH": database_path,
            "CAREER_AGENT_CANDIDATE_SANDBOX": "true",
            "CAREER_AGENT_CANDIDATE_ID_CUTOVER": "drain-and-replace-scoped-v2",
        },
        sandbox_outcome_plan=lambda _operation_id, attempt: (
            SandboxOutcome.INTERRUPTED_BEFORE_EFFECT
            if attempt == 1
            else SandboxOutcome.SUCCESS
        ),
    )
    try:
        status, started = _call(
            app,
            "/v1/candidate/runs",
            method="POST",
            body={
                "schema_version": 1,
                "run_id": "fresh-retry-approval-run",
                "keyword": "logistics",
                "candidate_profile": "Experienced logistics professional.",
                "location": "Karlsruhe",
            },
        )
        assert status == "201 Created"
        run_id = started["run_id"]
        approval_path = f"/v1/candidate/runs/{run_id}/approval"
        status, first_prompt = _call(app, approval_path)
        assert status == "200 OK"
        assert first_prompt["action_kind"] == "approve_application"

        first_approval = {
            "schema_version": 1,
            "run_id": run_id,
            "state_version": first_prompt["state_version"],
            "action_fingerprint": first_prompt["action_fingerprint"],
            "decision": "approve",
        }
        status, approved = _call(
            app, approval_path, method="POST", body=first_approval
        )
        assert status == "200 OK"
        assert approved["phase"] == CareerLoopPhase.APPLICATION_RECONCILIATION.value

        status_path = f"/v1/candidate/runs/{run_id}/status"
        status, ambiguous = _call(app, status_path)
        assert status == "200 OK"
        assert ambiguous["phase"] == CareerLoopPhase.APPLICATION_RECONCILIATION.value
        assert ambiguous["waiting_for_human"] is True

        reconciliation_path = (
            f"/v1/candidate/runs/{run_id}/application-reconciliation"
        )
        status, reconciled = _call(
            app,
            reconciliation_path,
            method="POST",
            body={
                "schema_version": 1,
                "state_version": ambiguous["state_version"],
                "submitted": False,
            },
        )
        assert status == "200 OK"
        assert reconciled["phase"] == CareerLoopPhase.APPLICATION_APPROVAL.value

        status, awaiting_retry_approval = _call(app, status_path)
        assert status == "200 OK"
        assert awaiting_retry_approval["phase"] == CareerLoopPhase.APPLICATION_APPROVAL.value
        assert awaiting_retry_approval["waiting_for_human"] is True
        assert awaiting_retry_approval["state_version"] > ambiguous["state_version"]

        status, retry_prompt = _call(app, approval_path)
        assert status == "200 OK"
        assert retry_prompt["action_kind"] == "approve_application"
        assert retry_prompt["state_version"] == awaiting_retry_approval["state_version"]
        assert retry_prompt["state_version"] > first_prompt["state_version"]
        # The immutable approved intent is unchanged; freshness comes from the
        # new state version, while the old versioned decision is rejected below.
        assert retry_prompt["action_fingerprint"] == first_prompt["action_fingerprint"]

        # The original approval is fenced out and cannot authorize the retry.
        assert _call(app, approval_path, method="POST", body=first_approval) == (
            "409 Conflict",
            {"error": "approval_conflict"},
        )
        assert _call(app, status_path) == ("200 OK", awaiting_retry_approval)

        database = SQLiteDatabase(database_path)
        try:
            operation_id, = database.connection.execute(
                "SELECT idempotency_key FROM sandbox_submission_attempts"
            ).fetchone()
            assert database.connection.execute(
                "SELECT attempt_no, outcome FROM sandbox_submission_attempts "
                "WHERE idempotency_key = ? ORDER BY attempt_no",
                (operation_id,),
            ).fetchall() == [
                (1, SandboxOutcome.INTERRUPTED_BEFORE_EFFECT.value)
            ]
            assert database.connection.execute(
                "SELECT status FROM external_action_operations WHERE operation_id = ?",
                (operation_id,),
            ).fetchone() == (ExternalActionStatus.PREPARED.value,)
            assert database.connection.execute(
                "SELECT COUNT(*) FROM sandbox_submission_ledger"
            ).fetchone() == (0,)
            application = database.connection.execute(
                "SELECT status, submission_claim_operation_id, submission_claim_owner_id "
                "FROM job_applications"
            ).fetchone()
            assert application == (JobApplicationStatus.SAVED.value, None, None)
        finally:
            database.close()

        retry_approval = {
            "schema_version": 1,
            "run_id": run_id,
            "state_version": retry_prompt["state_version"],
            "action_fingerprint": retry_prompt["action_fingerprint"],
            "decision": "approve",
        }
        status, result = _call(
            app, approval_path, method="POST", body=retry_approval
        )
        assert status == "200 OK"
        assert result["phase"] != CareerLoopPhase.APPLICATION_RECONCILIATION.value

        database = SQLiteDatabase(database_path)
        try:
            assert database.connection.execute(
                "SELECT attempt_no, outcome FROM sandbox_submission_attempts "
                "WHERE idempotency_key = ? ORDER BY attempt_no",
                (operation_id,),
            ).fetchall() == [
                (1, SandboxOutcome.INTERRUPTED_BEFORE_EFFECT.value),
                (2, SandboxOutcome.SUCCESS.value),
            ]
            assert database.connection.execute(
                "SELECT status FROM external_action_operations WHERE operation_id = ?",
                (operation_id,),
            ).fetchone() == (ExternalActionStatus.SUCCEEDED.value,)
            assert database.connection.execute(
                "SELECT COUNT(*), COALESCE(MAX(replays), 0) "
                "FROM sandbox_submission_ledger"
            ).fetchone() == (1, 0)
            application = database.connection.execute(
                "SELECT status, submission_claim_operation_id, submission_claim_owner_id "
                "FROM job_applications"
            ).fetchone()
            assert application == (JobApplicationStatus.APPLIED.value, None, None)
        finally:
            database.close()
    finally:
        app.close()


def test_submission_claim_release_is_idempotent_but_owner_scoped(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "submission-claim-release.sqlite"))
    try:
        repository = SQLiteJobApplicationRepository(database)
        repository.add(
            JobApplication(
                application_id="claim-release-app",
                user_id="candidate-1",
                job_id="claim-release-job",
                company_id="claim-release-company",
                status=JobApplicationStatus.SAVED,
                created_at=_NOW,
                updated_at=_NOW,
            )
        )
        repository.claim_submission(
            "claim-release-app",
            "operation-one",
            expected_version=1,
            claim_owner_id="run-one",
        )
        repository.release_submission(
            "claim-release-app", "operation-one", claim_owner_id="run-one"
        )
        # Recovery may repeat the release after the first commit but before the
        # corresponding candidate-run snapshot is durably advanced.
        repository.release_submission(
            "claim-release-app", "operation-one", claim_owner_id="run-one"
        )

        repository.claim_submission(
            "claim-release-app",
            "operation-two",
            expected_version=1,
            claim_owner_id="run-two",
        )
        with pytest.raises(ApplicationConflictError, match="no longer releasable"):
            repository.release_submission(
                "claim-release-app", "operation-two", claim_owner_id="run-one"
            )
        assert database.connection.execute(
            "SELECT submission_claim_operation_id, submission_claim_owner_id "
            "FROM job_applications WHERE application_id = ?",
            ("claim-release-app",),
        ).fetchone() == ("operation-two", "run-two")
    finally:
        database.close()


def test_prepared_no_effect_reconciliation_rechecks_provider_evidence():
    """A retry after partial recovery cannot bypass a newly inconsistent provider."""
    class Provider(FakeApplicationSubmissionAdapter):
        def __init__(self):
            super().__init__()
            self.verification_calls = 0

        def verify_submission(self, operation_id):
            self.verification_calls += 1
            return SubmissionEvidence(
                EvidenceState.PRESENT,
                job_id="job-1",
                application_id="application-1",
                provider_submission_id="fake:application-1",
                artifact_sha256="a" * 64,
                candidate_snapshot_sha256="b" * 64,
            )

    database = SQLiteDatabase()
    try:
        repository = SQLiteExternalActionOperationRepository(database)
        provider = Provider()
        service = ApplicationSubmissionService(
            provider,
            ExternalActionService(
                repository,
                ApplicationSubmissionService.action_adapter(provider),
            ),
            require_provider_evidence=True,
        )
        repository.create(
            ExternalActionOperation(
                "prepared-after-reconciliation",
                "application.submit",
                {"job_id": "job-1", "application_id": "application-1"},
            )
        )

        with pytest.raises(
            ReconciliationEvidenceError,
            match="Provider has not confirmed that no submission occurred",
        ):
            service.resolve_reconciliation(
                "prepared-after-reconciliation",
                submitted=False,
            )

        assert provider.verification_calls == 1
        assert repository.get("prepared-after-reconciliation").status == ExternalActionStatus.PREPARED
    finally:
        database.close()
