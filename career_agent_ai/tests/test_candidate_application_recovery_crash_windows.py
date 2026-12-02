from __future__ import annotations

import json
from datetime import datetime, timezone
from io import BytesIO

import pytest

from career_agent_ai.application.career.autonomous_career_loop import AutonomousCareerLoop
from career_agent_ai.application.career.autonomous_loop_models import CareerLoopPhase
from career_agent_ai.application.jobs.company import Company
from career_agent_ai.application.jobs.job import Job
from career_agent_ai.application.jobs.job_application_status import JobApplicationStatus
from career_agent_ai.application.jobs.location import Location
from career_agent_ai.application.runtime import build_candidate_sandbox_app_from_env
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_job_application_repository import (
    SQLiteJobApplicationRepository,
)
from career_agent_ai.application.storage.sqlite_sandbox_submission_provider import (
    SandboxOutcome,
)

_NOW = datetime(2026, 9, 28, 12, 0, tzinfo=timezone.utc)
_ENV = {
    "CAREER_AGENT_CANDIDATE_SANDBOX": "true",
    "CAREER_AGENT_CANDIDATE_ID_CUTOVER": "drain-and-replace-scoped-v2",
}


def _call(app, path: str, *, method: str = "GET", body=None):
    encoded = b"" if body is None else json.dumps(body).encode("utf-8")
    statuses = []
    response = app(
        {
            "REQUEST_METHOD": method,
            "PATH_INFO": path,
            "HTTP_AUTHORIZATION": "Bearer owner",
            "CONTENT_TYPE": "application/json",
            "CONTENT_LENGTH": str(len(encoded)),
            "wsgi.input": BytesIO(encoded),
        },
        lambda status, headers: statuses.append(status),
    )
    return statuses[0], json.loads(b"".join(response))


def _job() -> Job:
    return Job.create(
        job_id="recovery-crash-job",
        title="Operations Coordinator",
        company=Company("recovery-crash-company", "Sandbox Operations"),
        location=Location("Germany", "Karlsruhe"),
        description="operations coordination",
        created_at=_NOW,
    )


def _build_app(database_path: str):
    return build_candidate_sandbox_app_from_env(
        resolve_bearer=lambda token: "candidate-1" if token == "owner" else None,
        jobs=(_job(),),
        environ={**_ENV, "CAREER_AGENT_DB_PATH": database_path},
        sandbox_outcome_plan=lambda _operation_id, attempt: (
            SandboxOutcome.INTERRUPTED_BEFORE_EFFECT
            if attempt == 1
            else SandboxOutcome.SUCCESS
        ),
    )


def _start_ambiguous(app):
    status, started = _call(
        app,
        "/v1/candidate/runs",
        method="POST",
        body={
            "schema_version": 1,
            "run_id": "recovery-crash-run",
            "keyword": "operations",
            "candidate_profile": "Experienced operations professional.",
            "location": "Karlsruhe",
        },
    )
    assert status == "201 Created"
    run_id = started["run_id"]
    approval_path = f"/v1/candidate/runs/{run_id}/approval"
    status, prompt = _call(app, approval_path)
    assert status == "200 OK"
    assert prompt["action_kind"] == "approve_application"
    approval = {
        "schema_version": 1,
        "run_id": run_id,
        "state_version": prompt["state_version"],
        "action_fingerprint": prompt["action_fingerprint"],
        "decision": "approve",
    }
    status, result = _call(app, approval_path, method="POST", body=approval)
    assert status == "200 OK"
    assert result["phase"] == CareerLoopPhase.APPLICATION_RECONCILIATION.value
    status, ambiguous = _call(app, f"/v1/candidate/runs/{run_id}/status")
    assert status == "200 OK"
    assert ambiguous["waiting_for_human"] is True
    assert ambiguous["phase"] == CareerLoopPhase.APPLICATION_RECONCILIATION.value
    return run_id, ambiguous["state_version"], approval


def _reconcile_absent(app, run_id: str, state_version: int):
    return _call(
        app,
        f"/v1/candidate/runs/{run_id}/application-reconciliation",
        method="POST",
        body={
            "schema_version": 1,
            "state_version": state_version,
            "submitted": False,
        },
    )


def _assert_prepared_without_effect(database_path: str):
    database = SQLiteDatabase(database_path)
    try:
        (operation_id,) = database.connection.execute(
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
        ).fetchone() == ("prepared",)
        assert database.connection.execute(
            "SELECT COUNT(*) FROM sandbox_submission_ledger"
        ).fetchone() == (0,)
        assert database.connection.execute(
            "SELECT status, submission_claim_operation_id, submission_claim_owner_id "
            "FROM job_applications"
        ).fetchone() == (JobApplicationStatus.SAVED.value, None, None)
        return operation_id
    finally:
        database.close()


def _approve_retry(app, run_id: str, original_approval: dict):
    approval_path = f"/v1/candidate/runs/{run_id}/approval"
    status, prompt = _call(app, approval_path)
    assert status == "200 OK"
    assert prompt["action_kind"] == "approve_application"
    assert prompt["state_version"] > original_approval["state_version"]
    assert prompt["action_fingerprint"] == original_approval["action_fingerprint"]
    assert _call(app, approval_path, method="POST", body=original_approval) == (
        "409 Conflict",
        {"error": "approval_conflict"},
    )
    fresh = {
        "schema_version": 1,
        "run_id": run_id,
        "state_version": prompt["state_version"],
        "action_fingerprint": prompt["action_fingerprint"],
        "decision": "approve",
    }
    status, result = _call(app, approval_path, method="POST", body=fresh)
    assert status == "200 OK"
    assert result["phase"] != CareerLoopPhase.APPLICATION_RECONCILIATION.value


def _assert_one_effect_after_fresh_approval(database_path: str, operation_id: str):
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
        ).fetchone() == ("succeeded",)
        assert database.connection.execute(
            "SELECT COUNT(*), COALESCE(MAX(replays), 0) "
            "FROM sandbox_submission_ledger"
        ).fetchone() == (1, 0)
        assert database.connection.execute(
            "SELECT status, submission_claim_operation_id, submission_claim_owner_id "
            "FROM job_applications"
        ).fetchone() == (JobApplicationStatus.APPLIED.value, None, None)
    finally:
        database.close()


def test_restart_retries_absence_recovery_after_claim_release_commit(tmp_path, monkeypatch):
    """A crash after claim release but before loop save is safely replayable."""
    database_path = str(tmp_path / "claim-release-crash.sqlite")
    app = _build_app(database_path)
    run_id, state_version, original_approval = _start_ambiguous(app)

    original_release = SQLiteJobApplicationRepository.release_submission
    injected = {"pending": True}

    def release_then_crash(self, *args, **kwargs):
        original_release(self, *args, **kwargs)
        if injected["pending"]:
            injected["pending"] = False
            raise RuntimeError("simulated crash after committed claim release")

    monkeypatch.setattr(
        SQLiteJobApplicationRepository, "release_submission", release_then_crash
    )
    try:
        assert _reconcile_absent(app, run_id, state_version) == (
            "500 Internal Server Error",
            {"error": "internal_error"},
        )
    finally:
        app.close()

    # The first process committed the claim release but did not advance the loop
    # snapshot. A fresh process must revalidate PREPARED absence and repeat release.
    monkeypatch.setattr(
        SQLiteJobApplicationRepository, "release_submission", original_release
    )
    app = _build_app(database_path)
    try:
        operation_id = _assert_prepared_without_effect(database_path)
        status, recovered = _reconcile_absent(app, run_id, state_version)
        assert status == "200 OK"
        assert recovered["phase"] == CareerLoopPhase.APPLICATION_APPROVAL.value
        _assert_prepared_without_effect(database_path)
        _approve_retry(app, run_id, original_approval)
        _assert_one_effect_after_fresh_approval(database_path, operation_id)
    finally:
        app.close()


def test_continue_recovers_after_absence_snapshot_commit_before_prompt(tmp_path, monkeypatch):
    """A restart resumes APPLICATION_PREPARE without repeating provider work."""
    database_path = str(tmp_path / "approval-prompt-crash.sqlite")
    app = _build_app(database_path)
    run_id, state_version, original_approval = _start_ambiguous(app)

    original_continue = AutonomousCareerLoop._continue
    injected = {"pending": True}

    def crash_before_prompt(self, state):
        if state.phase == CareerLoopPhase.APPLICATION_PREPARE and injected["pending"]:
            injected["pending"] = False
            raise RuntimeError("simulated crash after recovery snapshot commit")
        return original_continue(self, state)

    monkeypatch.setattr(AutonomousCareerLoop, "_continue", crash_before_prompt)
    try:
        assert _reconcile_absent(app, run_id, state_version) == (
            "500 Internal Server Error",
            {"error": "internal_error"},
        )
        status, snapshot = _call(app, f"/v1/candidate/runs/{run_id}/status")
        assert status == "200 OK"
        assert snapshot["phase"] == CareerLoopPhase.APPLICATION_PREPARE.value
        assert snapshot["waiting_for_human"] is False
    finally:
        app.close()

    monkeypatch.setattr(AutonomousCareerLoop, "_continue", original_continue)
    app = _build_app(database_path)
    try:
        operation_id = _assert_prepared_without_effect(database_path)
        status, continued = _call(
            app, f"/v1/candidate/runs/{run_id}/continue", method="POST"
        )
        assert status == "200 OK"
        assert continued["phase"] == CareerLoopPhase.APPLICATION_APPROVAL.value
        _assert_prepared_without_effect(database_path)
        _approve_retry(app, run_id, original_approval)
        _assert_one_effect_after_fresh_approval(database_path, operation_id)
    finally:
        app.close()
