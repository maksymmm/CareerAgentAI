from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from io import BytesIO
from threading import Thread
from wsgiref.simple_server import WSGIRequestHandler, make_server

import pytest

from career_agent_ai.application.api import CandidateApprovalWSGIApp
from career_agent_ai.application.career.autonomous_loop_models import (
    CareerLoopPhase,
    CareerLoopRequest,
)
from career_agent_ai.application.jobs.company import Company
from career_agent_ai.application.jobs.job import Job
from career_agent_ai.application.jobs.location import Location
from career_agent_ai.application.runtime.composition import build_candidate_sandbox_app_from_env
from career_agent_ai.application.scheduling.calendar_adapter import CalendarEvidenceState
from career_agent_ai.application.scheduling.models import (
    ScheduleEvent,
    ScheduleEventType,
    ScheduleStatus,
)
from career_agent_ai.application.storage.sqlite_career_loop_repository import (
    SQLiteCareerLoopRepository,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_sandbox_calendar_provider import (
    SandboxCalendarOutcome,
    SQLiteSandboxCalendarProvider,
)
from career_agent_ai.application.storage.sqlite_scheduling_repository import (
    SQLiteSchedulingRepository,
)


OWNER = "candidate-1"
CREATED = datetime(2026, 11, 28, 9, 0, tzinfo=timezone.utc)
START = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)
PROFILE = (
    "Logistics professional with warehouse picking, packing, inventory control, "
    "new-employee onboarding, and daily workflow coordination experience."
)


def _job() -> Job:
    return Job.create(
        job_id="job-1",
        title="Logistics Coordinator",
        company=Company("company-1", "Acme Logistics"),
        location=Location("Germany", "Karlsruhe"),
        description="Warehouse logistics coordination",
        created_at=CREATED,
    )


def _request() -> CareerLoopRequest:
    return CareerLoopRequest(
        user_id=OWNER,
        keyword="Logistics",
        candidate_profile=PROFILE,
        location="Karlsruhe",
        sender="candidate@example.test",
        recipient="recruiter@example.test",
        message_subject="Application follow-up",
        message_body="Thank you for considering my application.",
        schedule_event_id="interview-1",
    )


def _seed_interview(database_path, run_id: str) -> None:
    database = SQLiteDatabase(str(database_path))
    try:
        SQLiteSchedulingRepository(database).create(
            ScheduleEvent(
                event_id="interview-1",
                candidate_id=OWNER,
                employer_name="Acme Logistics",
                event_type=ScheduleEventType.INTERVIEW,
                location="Hauptstrasse 1, Karlsruhe",
                start_at=START,
                end_at=START + timedelta(hours=1),
                timezone_name="Europe/Berlin",
                status=ScheduleStatus.PROPOSED,
                application_id=f"{run_id}:application",
                created_at=CREATED,
                updated_at=CREATED,
            )
        )
    finally:
        database.close()


def _runtime(database_path, calendar_plan):
    return build_candidate_sandbox_app_from_env(
        resolve_bearer=lambda token: OWNER if token == "valid" else None,
        jobs=(_job(),),
        environ={
            "CAREER_AGENT_CANDIDATE_SANDBOX": "true",
            "CAREER_AGENT_CANDIDATE_ID_CUTOVER": "drain-and-replace-scoped-v2",
            "CAREER_AGENT_DB_PATH": str(database_path),
            "CAREER_AGENT_ENV": "test",
        },
        sandbox_calendar_outcome_plan=calendar_plan,
    )


def _wsgi_request(app, method: str, path: str, payload=None):
    statuses = []
    encoded = b"" if payload is None else json.dumps(payload).encode("utf-8")
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "QUERY_STRING": "",
        "HTTP_AUTHORIZATION": "Bearer valid",
        "CONTENT_LENGTH": str(len(encoded)),
        "CONTENT_TYPE": "application/json",
        "wsgi.input": BytesIO(encoded),
    }
    body = b"".join(
        app(environ, lambda status, headers: statuses.append((status, headers)))
    )
    return statuses[0][0], json.loads(body)


def _approve(runtime, run_id: str) -> CareerLoopPhase:
    path = f"/v1/candidate/runs/{run_id}/approval"
    status, prompt = _wsgi_request(runtime, "GET", path)
    assert status == "200 OK"
    submission = {
        "schema_version": 1,
        "run_id": prompt["run_id"],
        "state_version": prompt["state_version"],
        "action_fingerprint": prompt["action_fingerprint"],
        "decision": "approve",
    }
    status, result = _wsgi_request(runtime, "POST", path, submission)
    assert status == "200 OK"
    return CareerLoopPhase(result["phase"])


def test_browser_reloads_and_reconciles_calendar_timeout_after_effect_without_replay(
    tmp_path,
):
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    database_path = tmp_path / "candidate-interview-timeout-restart.sqlite"
    client_run_id = "candidate-interview-timeout-restart"
    run_id = CandidateApprovalWSGIApp._owner_scoped_run_id(OWNER, client_run_id)
    _seed_interview(database_path, run_id)

    first_plan_calls = []

    def timeout_after_effect(operation_id: str, attempt: int):
        first_plan_calls.append((operation_id, attempt))
        return SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT

    first_runtime = _runtime(database_path, timeout_after_effect)
    try:
        started = first_runtime.start(_request(), run_id=client_run_id)
        assert started.run_id == run_id
        assert started.phase == CareerLoopPhase.APPLICATION_APPROVAL
        assert _approve(first_runtime, run_id) == CareerLoopPhase.MESSAGE_APPROVAL
        assert _approve(first_runtime, run_id) == CareerLoopPhase.INTERVIEW_APPROVAL
        assert _approve(first_runtime, run_id) == CareerLoopPhase.INTERVIEW_RECONCILIATION
    finally:
        first_runtime.close()

    database = SQLiteDatabase(str(database_path))
    try:
        state = SQLiteCareerLoopRepository(database).get(run_id)
        assert state is not None
        assert state.phase == CareerLoopPhase.INTERVIEW_RECONCILIATION
        assert state.pending_human_action is not None
        operation_id = state.pending_human_action.details["operation_id"]
        observed_version = state.version
    finally:
        database.close()

    assert first_plan_calls == [(operation_id, 1)]

    second_plan_calls = []

    def unexpected_replay(operation_id: str, attempt: int):
        second_plan_calls.append((operation_id, attempt))
        return SandboxCalendarOutcome.SUCCESS

    second_runtime = _runtime(database_path, unexpected_replay)
    recovered_status_code, recovered_status = _wsgi_request(
        second_runtime, "GET", f"/v1/candidate/runs/{run_id}/status"
    )
    assert recovered_status_code == "200 OK"
    assert recovered_status["phase"] == CareerLoopPhase.INTERVIEW_RECONCILIATION.value
    assert recovered_status["state_version"] == observed_version
    evidence_database = SQLiteDatabase(str(database_path))
    try:
        evidence_provider = SQLiteSandboxCalendarProvider(
            evidence_database, unexpected_replay
        )
        evidence = evidence_provider.verify_calendar_action(operation_id)
        assert evidence.state == CalendarEvidenceState.PRESENT
        assert evidence.event is not None
        provider_event_id = evidence.event.provider_event_id
        assert provider_event_id == "fake-interview-1"
    finally:
        evidence_database.close()

    class QuietHandler(WSGIRequestHandler):
        def log_message(self, format, *args):
            pass

    server = make_server(
        "127.0.0.1", 0, second_runtime, handler_class=QuietHandler
    )
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.goto(f"http://127.0.0.1:{server.server_port}/sandbox/candidate")
                page.locator("#token").fill("valid")
                page.locator("#run-id").fill(run_id)
                page.locator("#status").click()
                page.locator("#interview-reconciliation-state").get_by_text(
                    "Verify the calendar provider outcome outside this sandbox",
                    exact=False,
                ).wait_for()

                # A fresh page and runtime model the candidate returning after reload.
                page.locator("#interview-reconciliation-verified").check()
                page.locator("#provider-event-id").fill(provider_event_id)
                page.locator("#confirm-calendar-completed").click()
                page.locator("#result").get_by_text(
                    '"phase": "complete"', exact=False
                ).wait_for()
            finally:
                browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()
        second_runtime.close()

    final_database = SQLiteDatabase(str(database_path))
    try:
        final_state = SQLiteCareerLoopRepository(final_database).get(run_id)
        event = SQLiteSchedulingRepository(final_database).get("interview-1")
        attempt_rows = final_database.connection.execute(
            "SELECT attempt_no, outcome FROM sandbox_calendar_attempts "
            "WHERE operation_id = ? ORDER BY attempt_no",
            (operation_id,),
        ).fetchall()
        effect_row = final_database.connection.execute(
            "SELECT action, replays, event_json FROM sandbox_calendar_effects "
            "WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
        assert final_state is not None
        assert final_state.phase == CareerLoopPhase.COMPLETE
        assert event is not None
        assert event.status == ScheduleStatus.ACCEPTED
        assert event.version == 2
        assert event.provider_event_id == provider_event_id
        assert [(row[0], row[1]) for row in attempt_rows] == [
            (1, SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT.value)
        ]
        assert effect_row is not None
        assert effect_row[0] == "accept"
        assert effect_row[1] == 0
        assert json.loads(effect_row[2])["provider_event_id"] == provider_event_id
    finally:
        final_database.close()

    assert second_plan_calls == []
    assert first_plan_calls == [(operation_id, 1)]
