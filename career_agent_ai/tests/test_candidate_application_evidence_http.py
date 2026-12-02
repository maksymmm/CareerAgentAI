from __future__ import annotations

import json
from datetime import datetime, timezone
from io import BytesIO

from career_agent_ai.application.career.autonomous_loop_models import CareerLoopPhase
from career_agent_ai.application.external_actions import ExternalActionStatus
from career_agent_ai.application.jobs.company import Company
from career_agent_ai.application.jobs.job import Job
from career_agent_ai.application.jobs.location import Location
from career_agent_ai.application.runtime import build_candidate_sandbox_app_from_env
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_sandbox_submission_provider import (
    SandboxOutcome,
)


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


def test_corrupted_submission_evidence_is_a_non_mutating_candidate_http_conflict(tmp_path):
    """Corrupt provider evidence cannot resolve either candidate reconciliation claim."""
    database_path = str(tmp_path / "corrupted-application-evidence.sqlite")
    environ = {
        "CAREER_AGENT_DB_PATH": database_path,
        "CAREER_AGENT_CANDIDATE_SANDBOX": "true",
        "CAREER_AGENT_CANDIDATE_ID_CUTOVER": "drain-and-replace-scoped-v2",
    }
    jobs = (
        Job.create(
            job_id="evidence-job",
            title="Logistics Coordinator",
            company=Company("evidence-company", "Sandbox Logistics"),
            location=Location("Germany", "Karlsruhe"),
            description="logistics coordination",
            created_at=datetime(2026, 9, 28, 12, 0, tzinfo=timezone.utc),
        ),
    )
    app = build_candidate_sandbox_app_from_env(
        resolve_bearer=lambda token: "candidate-1" if token == "owner" else None,
        jobs=jobs,
        environ=environ,
        sandbox_outcome_plan=lambda _operation_id, _attempt: SandboxOutcome.TIMEOUT_AFTER_EFFECT,
    )
    try:
        status, started = _call(
            app,
            "/v1/candidate/runs",
            method="POST",
            body={
                "schema_version": 1,
                "run_id": "corrupted-evidence-run",
                "keyword": "logistics",
                "candidate_profile": "Experienced logistics professional.",
                "location": "Karlsruhe",
            },
        )
        assert status == "201 Created"
        run_id = started["run_id"]
        approval_path = f"/v1/candidate/runs/{run_id}/approval"
        status, prompt = _call(app, approval_path)
        assert status == "200 OK"
        assert prompt["action_kind"] == "approve_application"
        status, result = _call(
            app,
            approval_path,
            method="POST",
            body={
                "schema_version": 1,
                "run_id": run_id,
                "state_version": prompt["state_version"],
                "action_fingerprint": prompt["action_fingerprint"],
                "decision": "approve",
            },
        )
        assert status == "200 OK"
        assert result == {
            "run_id": run_id,
            "phase": CareerLoopPhase.APPLICATION_RECONCILIATION.value,
        }

        status_path = f"/v1/candidate/runs/{run_id}/status"
        status, before = _call(app, status_path)
        assert status == "200 OK"
        assert before["phase"] == CareerLoopPhase.APPLICATION_RECONCILIATION.value
        assert before["waiting_for_human"] is True

        database = SQLiteDatabase(database_path)
        try:
            ledger = database.connection.execute(
                "SELECT idempotency_key, application_id, provider_submission_id, replays "
                "FROM sandbox_submission_ledger"
            ).fetchall()
            assert len(ledger) == 1
            operation_id, application_id, provider_submission_id, replays = ledger[0]
            assert application_id
            assert provider_submission_id == f"fake:{application_id}"
            assert replays == 0
            attempts = database.connection.execute(
                "SELECT attempt_no, outcome FROM sandbox_submission_attempts "
                "WHERE idempotency_key = ? ORDER BY attempt_no",
                (operation_id,),
            ).fetchall()
            assert attempts == [(1, SandboxOutcome.TIMEOUT_AFTER_EFFECT.value)]
            operation = database.connection.execute(
                "SELECT status FROM external_action_operations WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()
            assert operation == (ExternalActionStatus.RECONCILIATION_REQUIRED.value,)

            # Keep the intent and attempt intact but make the durable effect disagree
            # with the original fingerprint. The provider must classify this as
            # unverifiable rather than PRESENT or ABSENT_CONFIRMED.
            database.connection.execute(
                "UPDATE sandbox_submission_ledger SET fingerprint = ? "
                "WHERE idempotency_key = ?",
                ("0" * 64, operation_id),
            )
            database.connection.commit()
        finally:
            database.close()

        reconciliation_path = (
            f"/v1/candidate/runs/{run_id}/application-reconciliation"
        )
        for submitted, provider_id in (
            (True, provider_submission_id),
            (False, None),
        ):
            body = {
                "schema_version": 1,
                "state_version": before["state_version"],
                "submitted": submitted,
            }
            if provider_id is not None:
                body["provider_submission_id"] = provider_id
            assert _call(
                app, reconciliation_path, method="POST", body=body
            ) == ("409 Conflict", {"error": "approval_conflict"})
            status, after = _call(app, status_path)
            assert status == "200 OK"
            assert after == before

        database = SQLiteDatabase(database_path)
        try:
            operation = database.connection.execute(
                "SELECT status FROM external_action_operations WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()
            assert operation == (ExternalActionStatus.RECONCILIATION_REQUIRED.value,)
            attempts_after = database.connection.execute(
                "SELECT attempt_no, outcome FROM sandbox_submission_attempts "
                "WHERE idempotency_key = ? ORDER BY attempt_no",
                (operation_id,),
            ).fetchall()
            assert attempts_after == attempts
            ledger_after = database.connection.execute(
                "SELECT fingerprint, provider_submission_id, replays "
                "FROM sandbox_submission_ledger WHERE idempotency_key = ?",
                (operation_id,),
            ).fetchone()
            assert ledger_after == ("0" * 64, provider_submission_id, 0)
            assert database.connection.execute(
                "SELECT COUNT(*) FROM sandbox_submission_ledger"
            ).fetchone() == (1,)
        finally:
            database.close()
    finally:
        app.close()
