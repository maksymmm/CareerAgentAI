"""Production-composition regression for UNKNOWN application evidence over HTTP."""

from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json

from career_agent_ai.application.career.autonomous_loop_models import CareerLoopRequest
from career_agent_ai.application.career.application_submission import (
    EvidenceState,
    SubmissionEvidence,
)
from career_agent_ai.application.jobs.company import Company
from career_agent_ai.application.jobs.job import Job
from career_agent_ai.application.jobs.location import Location
from career_agent_ai.application.runtime import composition
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_sandbox_submission_provider import (
    SandboxOutcome,
    SQLiteSandboxSubmissionProvider,
)


def _request(app, *, method, path, body=None, token="valid"):
    statuses = []
    encoded = b"" if body is None else json.dumps(body).encode("utf-8")
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "QUERY_STRING": "",
        "HTTP_AUTHORIZATION": "Bearer " + token if token else "",
        "CONTENT_LENGTH": str(len(encoded)),
        "CONTENT_TYPE": "application/json",
        "wsgi.input": BytesIO(encoded),
    }
    response = b"".join(
        app(environ, lambda status, headers: statuses.append((status, headers)))
    )
    return statuses[0], json.loads(response)


def test_unknown_application_evidence_fails_closed_over_candidate_http_without_mutation(
    tmp_path, monkeypatch
):
    class ControlledSubmissionProvider(SQLiteSandboxSubmissionProvider):
        allow_present = False

        def verify_submission(self, operation_id):
            if not type(self).allow_present:
                return SubmissionEvidence(EvidenceState.UNKNOWN)
            return super().verify_submission(operation_id)

    monkeypatch.setattr(
        composition, "SQLiteSandboxSubmissionProvider", ControlledSubmissionProvider
    )
    database_path = str(tmp_path / "candidate-unknown-application.sqlite")
    user_id = "candidate-application-1"
    client_run_id = "unknown-application-http"
    job = Job.create(
        job_id="job-application-1",
        title="Logistics Coordinator",
        company=Company("company-application-1", "Acme Logistics"),
        location=Location("Germany", "Karlsruhe"),
        description="Warehouse logistics coordination",
        created_at=datetime(2026, 11, 10, 9, tzinfo=timezone.utc),
    )
    runtime = composition.RuntimeCandidateApp(
        database_path=database_path,
        jobs=(job,),
        resolve_bearer=lambda token: user_id if token == "valid" else None,
        sandbox_outcome_plan=lambda _operation_id, _attempt: SandboxOutcome.TIMEOUT_AFTER_EFFECT,
    )

    def approve_application(run_id):
        approval_path = "/v1/candidate/runs/{}/approval".format(run_id)
        (status, _), prompt = _request(
            runtime, method="GET", path=approval_path
        )
        assert status == "200 OK"
        (status, _), result = _request(
            runtime,
            method="POST",
            path=approval_path,
            body={
                "schema_version": prompt["schema_version"],
                "run_id": prompt["run_id"],
                "state_version": prompt["state_version"],
                "action_fingerprint": prompt["action_fingerprint"],
                "decision": "approve",
            },
        )
        assert status == "200 OK"
        return result

    def durable_snapshot(run_id, application_id, operation_id):
        database = SQLiteDatabase(database_path)
        try:
            connection = database.connection
            operation = connection.execute(
                "SELECT status FROM external_action_operations WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()
            application = connection.execute(
                "SELECT status, version, submission_claim_operation_id, "
                "submission_claim_owner_id FROM job_applications WHERE application_id = ?",
                (application_id,),
            ).fetchone()
            attempts = tuple(
                row[0]
                for row in connection.execute(
                    "SELECT outcome FROM sandbox_submission_attempts "
                    "WHERE idempotency_key = ? ORDER BY attempt_no",
                    (operation_id,),
                ).fetchall()
            )
            ledger = connection.execute(
                "SELECT COUNT(*), COALESCE(MAX(replays), 0), "
                "MAX(provider_submission_id) FROM sandbox_submission_ledger "
                "WHERE idempotency_key = ?",
                (operation_id,),
            ).fetchone()
            loop = connection.execute(
                "SELECT version, phase, execution_claim_owner, execution_claim_expires_at "
                "FROM autonomous_career_loops WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            return (
                None if operation is None else operation[0],
                application,
                attempts,
                ledger,
                loop,
            )
        finally:
            database.close()

    try:
        started = runtime.start(
            CareerLoopRequest(
                user_id=user_id,
                keyword="Logistics",
                candidate_profile=(
                    "Logistics professional with warehouse picking, packing, "
                    "inventory control and workflow coordination experience."
                ),
            ),
            run_id=client_run_id,
        )
        assert started.phase.value == "application_approval"
        assert started.application_id is not None
        run_id = started.run_id
        application_id = started.application_id
        operation_id = "application-submit:" + sha256(
            application_id.encode("utf-8")
        ).hexdigest()
        provider_submission_id = "fake:" + application_id

        approved = approve_application(run_id)
        assert approved["phase"] == "application_reconciliation"

        status_path = "/v1/candidate/runs/{}/status".format(run_id)
        reconciliation_path = (
            "/v1/candidate/runs/{}/application-reconciliation".format(run_id)
        )
        (status, _), observed = _request(
            runtime, method="GET", path=status_path
        )
        assert status == "200 OK"
        assert observed["phase"] == "application_reconciliation"
        observed_version = observed["state_version"]
        baseline = durable_snapshot(run_id, application_id, operation_id)
        assert baseline[0] == "reconciliation_required"
        assert baseline[1][0] == "saved"
        assert baseline[1][2:] == (operation_id, run_id)
        assert baseline[2] == ("timeout_after_effect",)
        assert baseline[3] == (1, 0, provider_submission_id)
        assert baseline[4] == (
            observed_version,
            "application_reconciliation",
            None,
            None,
        )

        claims = (
            {
                "schema_version": 1,
                "state_version": observed_version,
                "submitted": True,
                "provider_submission_id": provider_submission_id,
            },
            {
                "schema_version": 1,
                "state_version": observed_version,
                "submitted": False,
            },
        )
        for claim in claims:
            (status, headers), body = _request(
                runtime,
                method="POST",
                path=reconciliation_path,
                body=claim,
            )
            assert status == "409 Conflict"
            assert body == {"error": "approval_conflict"}
            assert ("Cache-Control", "no-store") in headers

            (status, _), refreshed = _request(
                runtime, method="GET", path=status_path
            )
            assert status == "200 OK"
            assert refreshed["phase"] == "application_reconciliation"
            assert refreshed["state_version"] == observed_version
            assert durable_snapshot(run_id, application_id, operation_id) == baseline

        ControlledSubmissionProvider.allow_present = True
        (status, _), fresh = _request(
            runtime, method="GET", path=status_path
        )
        assert status == "200 OK"
        assert fresh["state_version"] == observed_version
        (status, _), resolved = _request(
            runtime,
            method="POST",
            path=reconciliation_path,
            body={
                "schema_version": 1,
                "state_version": fresh["state_version"],
                "submitted": True,
                "provider_submission_id": provider_submission_id,
            },
        )
        assert status == "200 OK"
        assert resolved == {"run_id": run_id, "phase": "complete"}

        final = durable_snapshot(run_id, application_id, operation_id)
        assert final[0] == "succeeded"
        assert final[1][0] == "applied"
        assert final[1][2:] == (None, None)
        assert final[2] == baseline[2]
        assert final[3] == (1, 1, provider_submission_id)
        assert final[4][0] > observed_version
        assert final[4][1] == "complete"
        assert final[4][2:] == (None, None)
    finally:
        runtime.close()
