from __future__ import annotations

import pytest

from career_agent_ai.application.runtime import composition
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase


def test_candidate_loop_wires_each_outcome_plan_to_its_matching_provider(
    tmp_path, monkeypatch
):
    submission_plan = lambda _operation_id, _attempt: None
    communication_plan = lambda _operation_id, _attempt: None
    calendar_plan = lambda _operation_id, _attempt: None
    captured = {}

    original_submission = composition.SQLiteSandboxSubmissionProvider
    original_communication = composition.SQLiteSandboxCommunicationProvider
    original_calendar = composition.SQLiteSandboxCalendarProvider

    def capture(name, factory):
        def build(database, plan=None):
            captured[name] = plan
            return factory(database, plan)

        return build

    monkeypatch.setattr(
        composition,
        "SQLiteSandboxSubmissionProvider",
        capture("submission", original_submission),
    )
    monkeypatch.setattr(
        composition,
        "SQLiteSandboxCommunicationProvider",
        capture("communication", original_communication),
    )
    monkeypatch.setattr(
        composition,
        "SQLiteSandboxCalendarProvider",
        capture("calendar", original_calendar),
    )

    database = SQLiteDatabase(str(tmp_path / "candidate-provider-plans.sqlite"))
    try:
        loop = composition._build_candidate_loop(
            database,
            (),
            submission_plan,
            communication_plan,
            calendar_plan,
        )
        assert loop is not None
    finally:
        database.close()

    assert captured == {
        "submission": submission_plan,
        "communication": communication_plan,
        "calendar": calendar_plan,
    }


def test_candidate_sandbox_factory_propagates_provider_plans_to_runtime_start(
    tmp_path, monkeypatch
):
    submission_plan = lambda _operation_id, _attempt: None
    communication_plan = lambda _operation_id, _attempt: None
    calendar_plan = lambda _operation_id, _attempt: None
    plans = (submission_plan, communication_plan, calendar_plan)
    captured = []

    class Loop:
        def start(self, request, *, run_id=None):
            return "started"

    def build_loop(
        database,
        jobs,
        outcome_plan=None,
        communication_outcome_plan=None,
        calendar_outcome_plan=None,
    ):
        captured.append(
            (outcome_plan, communication_outcome_plan, calendar_outcome_plan)
        )
        return Loop()

    monkeypatch.setattr(composition, "_build_candidate_loop", build_loop)
    database_path = tmp_path / "candidate-runtime.sqlite"
    runtime = composition.build_candidate_sandbox_app_from_env(
        resolve_bearer=lambda _token: "candidate-1",
        jobs=(),
        environ={
            "CAREER_AGENT_CANDIDATE_SANDBOX": "true",
            "CAREER_AGENT_CANDIDATE_ID_CUTOVER": "drain-and-replace-scoped-v2",
            "CAREER_AGENT_DB_PATH": str(database_path),
            "CAREER_AGENT_ENV": "test",
        },
        sandbox_outcome_plan=submission_plan,
        sandbox_communication_outcome_plan=communication_plan,
        sandbox_calendar_outcome_plan=calendar_plan,
    )
    try:
        assert captured == [plans]
        assert runtime.start(object()) == "started"
        assert captured == [plans, plans]
    finally:
        runtime.close()


@pytest.mark.parametrize(
    "plan_name",
    [
        "sandbox_outcome_plan",
        "sandbox_communication_outcome_plan",
        "sandbox_calendar_outcome_plan",
    ],
)
def test_candidate_sandbox_factory_rejects_non_callable_plans_before_storage(
    tmp_path, plan_name
):
    database_path = tmp_path / "must-not-be-created.sqlite"
    arguments = {
        "resolve_bearer": lambda _token: "candidate-1",
        "jobs": (),
        "environ": {
            "CAREER_AGENT_CANDIDATE_SANDBOX": "true",
            "CAREER_AGENT_CANDIDATE_ID_CUTOVER": "drain-and-replace-scoped-v2",
            "CAREER_AGENT_DB_PATH": str(database_path),
            "CAREER_AGENT_ENV": "test",
        },
        plan_name: object(),
    }

    with pytest.raises(TypeError, match=plan_name):
        composition.build_candidate_sandbox_app_from_env(**arguments)

    assert not database_path.exists()
