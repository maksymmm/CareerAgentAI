"""Deterministic regression coverage for durable career-run lease renewal."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from career_agent_ai.application.career.career_plan import CareerPlan, CareerPlanStep
from career_agent_ai.application.career.career_run_repository import CareerRunConflictError
from career_agent_ai.application.career.career_run_state import CareerRunState
from career_agent_ai.application.storage.sqlite_career_run_repository import (
    SQLiteCareerRunRepository,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.workflow.workflow import Workflow
from career_agent_ai.application.workflow.workflow_engine import WorkflowEngine
from career_agent_ai.application.workflow.workflow_step import WorkflowStep


def _repository(tmp_path, *, in_memory: bool = False):
    path = ":memory:" if in_memory else str(tmp_path / "career-run-lease.sqlite")
    database = SQLiteDatabase(path)
    repository = SQLiteCareerRunRepository(database)
    engine = WorkflowEngine()
    engine.start(
        Workflow(
            workflow_id="workflow-lease",
            name="Career run lease",
            description="Deterministic lease fixture",
            steps=(
                WorkflowStep(
                    id="step-1",
                    name="Search",
                    order=1,
                    task="search",
                ),
            ),
        )
    )
    state = CareerRunState(
        run_id="run-lease",
        user_id="candidate-1",
        objective="Find a suitable role",
        plan=CareerPlan(
            objective="Find a suitable role",
            steps=(
                CareerPlanStep(
                    id="step-1",
                    action="job_search",
                    description="Search for suitable roles",
                ),
            ),
        ),
        payload={},
        workflow_engine=engine,
    )
    repository.save(state)
    return database, repository


def _lease_row(database: SQLiteDatabase):
    return database.connection.execute(
        "SELECT lease_owner, lease_expires_at FROM career_runs WHERE run_id = ?",
        ("run-lease",),
    ).fetchone()


@pytest.mark.parametrize("in_memory", [False, True])
def test_renew_lease_extends_only_the_active_owner_lease(tmp_path, in_memory):
    database, repository = _repository(tmp_path, in_memory=in_memory)
    repository.acquire_lease("run-lease", "worker-a", ttl_seconds=120)
    before_owner, before_expiry = _lease_row(database)

    repository.renew_lease("run-lease", "worker-a", ttl_seconds=240)

    after_owner, after_expiry = _lease_row(database)
    assert before_owner == after_owner == "worker-a"
    assert datetime.fromisoformat(after_expiry) > datetime.fromisoformat(before_expiry)
    database.close()


def test_expired_worker_cannot_resurrect_its_lease(tmp_path):
    database, repository = _repository(tmp_path)
    repository.acquire_lease("run-lease", "worker-a", ttl_seconds=120)
    expired_at = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()
    database.connection.execute(
        "UPDATE career_runs SET lease_expires_at = ? WHERE run_id = ?",
        (expired_at, "run-lease"),
    )
    database.connection.commit()

    with pytest.raises(CareerRunConflictError, match="no longer owned"):
        repository.renew_lease("run-lease", "worker-a", ttl_seconds=240)

    assert _lease_row(database) == ("worker-a", expired_at)
    database.close()


def test_recovered_owner_can_renew_but_stale_owner_cannot(tmp_path):
    database, repository = _repository(tmp_path)
    repository.acquire_lease("run-lease", "worker-old", ttl_seconds=120)
    database.connection.execute(
        "UPDATE career_runs SET lease_expires_at = ? WHERE run_id = ?",
        (
            (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat(),
            "run-lease",
        ),
    )
    database.connection.commit()

    repository.acquire_lease("run-lease", "worker-new", ttl_seconds=120)
    with pytest.raises(CareerRunConflictError, match="no longer owned"):
        repository.renew_lease("run-lease", "worker-old", ttl_seconds=240)

    repository.renew_lease("run-lease", "worker-new", ttl_seconds=240)
    assert _lease_row(database)[0] == "worker-new"
    database.close()


def test_malformed_expiry_fails_closed_during_renewal(tmp_path):
    database, repository = _repository(tmp_path)
    repository.acquire_lease("run-lease", "worker-a", ttl_seconds=120)
    database.connection.execute(
        "UPDATE career_runs SET lease_expires_at = ? WHERE run_id = ?",
        ("not-an-iso-timestamp", "run-lease"),
    )
    database.connection.commit()

    with pytest.raises(CareerRunConflictError, match="no longer owned"):
        repository.renew_lease("run-lease", "worker-a", ttl_seconds=240)

    assert _lease_row(database) == ("worker-a", "not-an-iso-timestamp")
    database.close()


def test_late_heartbeat_for_deleted_terminal_run_is_harmless(tmp_path):
    database, repository = _repository(tmp_path)
    repository.acquire_lease("run-lease", "worker-a", ttl_seconds=120)
    repository.delete("run-lease", lease_owner="worker-a")

    repository.renew_lease("run-lease", "worker-a", ttl_seconds=240)

    assert _lease_row(database) is None
    database.close()


def test_renew_lease_compares_offset_expiry_by_instant(tmp_path):
    database, repository = _repository(tmp_path)
    repository.acquire_lease("run-lease", "worker-a", ttl_seconds=120)
    future = datetime.now(timezone.utc) + timedelta(seconds=120)
    local_offset = timezone(timedelta(hours=-5))
    offset_expiry = future.astimezone(local_offset).isoformat()
    database.connection.execute(
        "UPDATE career_runs SET lease_expires_at = ? WHERE run_id = ?",
        (offset_expiry, "run-lease"),
    )
    database.connection.commit()

    repository.renew_lease("run-lease", "worker-a", ttl_seconds=240)

    owner, renewed_expiry = _lease_row(database)
    assert owner == "worker-a"
    assert datetime.fromisoformat(renewed_expiry) > datetime.now(timezone.utc)
    database.close()
