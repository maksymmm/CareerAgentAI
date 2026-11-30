"""Production-composition regression for UNKNOWN interview evidence over HTTP."""

from __future__ import annotations

from datetime import datetime, timezone
from io import BytesIO
import json

from career_agent_ai.application.career.autonomous_loop_models import CareerLoopRequest
from career_agent_ai.application.scheduling.calendar_adapter import (
    CalendarEvidence,
    CalendarEvidenceState,
)
from career_agent_ai.application.scheduling.models import (
    ScheduleEvent,
    ScheduleEventType,
)
from career_agent_ai.application.runtime import composition
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_sandbox_calendar_provider import (
    SandboxCalendarOutcome,
    SQLiteSandboxCalendarProvider,
)
from career_agent_ai.application.storage.sqlite_sandbox_submission_provider import (
    SandboxOutcome,
)
from career_agent_ai.application.storage.sqlite_scheduling_repository import (
    SQLiteSchedulingRepository,
)
from career_agent_ai.application.jobs.company import Company
from career_agent_ai.application.jobs.job import Job
from career_agent_ai.application.jobs.location import Location


def _request(app, *, method, path, body=None, token="valid"):
    """Send one authenticated WSGI request and decode its JSON response."""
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


def _approve_current_action(runtime, run_id):
    """Approve exactly the prompt currently returned by the candidate endpoint."""
    path = "/v1/candidate/runs/{}/approval".format(run_id)
    (status, _), prompt = _request(runtime, method="GET", path=path)
    assert status == "200 OK"
    (status, _), result = _request(
        runtime,
        method="POST",
        path=path,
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


def _durable_snapshot(database_path, run_id, event_id, operation_id):
    """Read the exact operation, event, provider ledger and run lease state."""
    database = SQLiteDatabase(database_path)
    try:
        connection = database.connection
        operation = connection.execute(
            "SELECT status FROM external_action_operations WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
        event = connection.execute(
            "SELECT status, version, provider_event_id, active_action_operation_id "
            "FROM scheduling_events WHERE event_id = ?",
            (event_id,),
        ).fetchone()
        attempts = tuple(
            row[0]
            for row in connection.execute(
                "SELECT outcome FROM sandbox_calendar_attempts "
                "WHERE operation_id = ? ORDER BY attempt_no",
                (operation_id,),
            ).fetchall()
        )
        ledger = connection.execute(
            "SELECT COUNT(*), COALESCE(MAX(replays), 0), MAX(action) "
            "FROM sandbox_calendar_effects WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
        loop = connection.execute(
            "SELECT version, phase, execution_claim_owner, execution_claim_expires_at "
            "FROM autonomous_career_loops WHERE run_id = ?",
            (run_id,),
        ).fetchone()
        return (
            None if operation is None else operation[0],
            event,
            attempts,
            ledger,
            loop,
        )
    finally:
        database.close()


def test_unknown_interview_evidence_fails_closed_over_candidate_http_without_mutation(
    tmp_path, monkeypatch
):
    """Reject both candidate claims until the same sandbox operation is authoritative."""
    class ControlledCalendarProvider(SQLiteSandboxCalendarProvider):
        allow_present = False

        def __init__(self, database):
            super().__init__(
                database,
                lambda _operation_id, _attempt: SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT,
            )

        def verify_calendar_action(self, operation_id):
            if not type(self).allow_present:
                return CalendarEvidence(CalendarEvidenceState.UNKNOWN)
            return super().verify_calendar_action(operation_id)

    monkeypatch.setattr(
        composition, "SQLiteSandboxCalendarProvider", ControlledCalendarProvider
    )
    database_path = str(tmp_path / "candidate-unknown-interview.sqlite")
    user_id = "candidate-interview-1"
    client_run_id = "unknown-interview-http"
    event_id = "interview-event-unknown-1"
    provider_event_id = "fake-" + event_id
    job = Job.create(
        job_id="job-interview-1",
        title="Logistics Coordinator",
        company=Company("company-interview-1", "Acme Logistics"),
        location=Location("Germany", "Karlsruhe"),
        description="Warehouse logistics coordination",
        created_at=datetime(2026, 11, 10, 9, tzinfo=timezone.utc),
    )
    runtime = composition.RuntimeCandidateApp(
        database_path=database_path,
        jobs=(job,),
        resolve_bearer=lambda token: user_id if token == "valid" else None,
        sandbox_outcome_plan=lambda _operation_id, _attempt: SandboxOutcome.SUCCESS,
    )

    try:
        started = runtime.start(
            CareerLoopRequest(
                user_id=user_id,
                keyword="Logistics",
                candidate_profile=(
                    "Logistics professional with warehouse picking, packing, "
                    "inventory control and workflow coordination experience."
                ),
                sender="candidate@example.test",
                recipient="recruiter@example.test",
                message_subject="Application follow-up",
                message_body="Thank you for considering my application.",
                schedule_event_id=event_id,
            ),
            run_id=client_run_id,
        )
        assert started.phase.value == "application_approval"
        assert started.application_id is not None
        run_id = started.run_id

        database = SQLiteDatabase(database_path)
        try:
            SQLiteSchedulingRepository(database).create(
                ScheduleEvent(
                    event_id=event_id,
                    candidate_id=user_id,
                    employer_name="Acme Logistics",
                    event_type=ScheduleEventType.INTERVIEW,
                    location="Hauptstrasse 1, Karlsruhe",
                    start_at=datetime(2026, 12, 3, 9, tzinfo=timezone.utc),
                    end_at=datetime(2026, 12, 3, 10, tzinfo=timezone.utc),
                    timezone_name="Europe/Berlin",
                    application_id=started.application_id,
                    created_at=datetime(2026, 11, 10, 9, tzinfo=timezone.utc),
                    updated_at=datetime(2026, 11, 10, 9, tzinfo=timezone.utc),
                )
            )
        finally:
            database.close()

        assert _approve_current_action(runtime, run_id)["phase"] == "message_approval"
        assert _approve_current_action(runtime, run_id)["phase"] == "interview_approval"
        assert (
            _approve_current_action(runtime, run_id)["phase"]
            == "interview_reconciliation"
        )

        status_path = "/v1/candidate/runs/{}/status".format(run_id)
        reconciliation_path = (
            "/v1/candidate/runs/{}/interview-reconciliation".format(run_id)
        )
        (status, _), observed = _request(
            runtime, method="GET", path=status_path
        )
        assert status == "200 OK"
        assert observed["phase"] == "interview_reconciliation"
        observed_version = observed["state_version"]

        database = SQLiteDatabase(database_path)
        try:
            operation_rows = database.connection.execute(
                "SELECT operation_id FROM external_action_operations "
                "WHERE action_type = 'calendar.accept'"
            ).fetchall()
            assert len(operation_rows) == 1
            operation_id = operation_rows[0][0]
        finally:
            database.close()

        baseline = _durable_snapshot(
            database_path, run_id, event_id, operation_id
        )
        assert baseline[0] == "reconciliation_required"
        assert baseline[1] == ("proposed", 1, None, operation_id)
        assert baseline[2] == ("timeout_after_effect",)
        assert baseline[3] == (1, 0, "accept")
        assert baseline[4] == (
            observed_version,
            "interview_reconciliation",
            None,
            None,
        )

        claims = (
            {
                "schema_version": 1,
                "state_version": observed_version,
                "completed": True,
                "provider_event_id": provider_event_id,
            },
            {
                "schema_version": 1,
                "state_version": observed_version,
                "completed": False,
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
            assert refreshed["phase"] == "interview_reconciliation"
            assert refreshed["state_version"] == observed_version
            assert (
                _durable_snapshot(database_path, run_id, event_id, operation_id)
                == baseline
            )

        ControlledCalendarProvider.allow_present = True
        (status, _), fresh = _request(
            runtime, method="GET", path=status_path
        )
        assert status == "200 OK"
        assert fresh["state_version"] == observed_version

        (status, headers), false_claim = _request(
            runtime,
            method="POST",
            path=reconciliation_path,
            body={
                "schema_version": 1,
                "state_version": fresh["state_version"],
                "completed": False,
            },
        )
        assert status == "409 Conflict"
        assert false_claim == {"error": "approval_conflict"}
        assert ("Cache-Control", "no-store") in headers
        assert (
            _durable_snapshot(database_path, run_id, event_id, operation_id)
            == baseline
        )

        (status, _), resolved = _request(
            runtime,
            method="POST",
            path=reconciliation_path,
            body={
                "schema_version": 1,
                "state_version": fresh["state_version"],
                "completed": True,
                "provider_event_id": provider_event_id,
            },
        )
        assert status == "200 OK"
        assert resolved == {"run_id": run_id, "phase": "complete"}

        final = _durable_snapshot(
            database_path, run_id, event_id, operation_id
        )
        assert final[0] == "succeeded"
        assert final[1] == ("accepted", 2, provider_event_id, None)
        assert final[2] == baseline[2]
        assert final[3] == baseline[3]
        assert final[4][0] > observed_version
        assert final[4][1] == "complete"
        assert final[4][2:] == (None, None)
    finally:
        runtime.close()
