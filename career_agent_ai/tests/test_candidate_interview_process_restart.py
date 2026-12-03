"""OS-process crash recovery for a committed sandbox interview effect."""

from __future__ import annotations

from datetime import datetime, timezone
from io import BytesIO
import json
import multiprocessing
import os

from career_agent_ai.application.career.autonomous_loop_models import CareerLoopRequest
from career_agent_ai.application.jobs.company import Company
from career_agent_ai.application.jobs.job import Job
from career_agent_ai.application.jobs.location import Location
from career_agent_ai.application.runtime import composition
from career_agent_ai.application.scheduling.models import (
    ScheduleEvent,
    ScheduleEventType,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_sandbox_calendar_provider import (
    SQLiteSandboxCalendarProvider,
)
from career_agent_ai.application.storage.sqlite_sandbox_submission_provider import (
    SandboxOutcome,
)
from career_agent_ai.application.storage.sqlite_scheduling_repository import (
    SQLiteSchedulingRepository,
)


class _ExitAfterCalendarCommit(SQLiteSandboxCalendarProvider):
    """Terminate the child OS process immediately after its calendar effect commits."""

    def _deliver(
        self,
        action,
        operation_id,
        delivered,
        *,
        source_event=None,
        intent_arguments=(),
    ):
        result = super()._deliver(
            action,
            operation_id,
            delivered,
            source_event=source_event,
            intent_arguments=intent_arguments,
        )
        if action == "accept":
            os._exit(73)
        return result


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


def _crash_worker(database_path, user_id, run_id, child_pipe):
    """Crash a fresh OS process after the sandbox calendar effect is durable."""
    child_pipe.send(os.getpid())
    child_pipe.close()
    composition.SQLiteSandboxCalendarProvider = _ExitAfterCalendarCommit
    runtime = composition.RuntimeCandidateApp(
        database_path=database_path,
        jobs=(),
        resolve_bearer=lambda token: user_id if token == "valid" else None,
    )
    path = "/v1/candidate/runs/{}/approval".format(run_id)
    (status, _), prompt = _request(runtime, method="GET", path=path)
    if status != "200 OK":
        os._exit(71)
    _request(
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
    os._exit(72)


def _calendar_durable_snapshot(database_path, run_id, event_id):
    """Read operation, event, provider ledger and run-lease state after restart."""
    database = SQLiteDatabase(database_path)
    try:
        connection = database.connection
        operation = connection.execute(
            "SELECT operation_id, status FROM external_action_operations "
            "WHERE action_type = 'calendar.accept'"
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
                (None if operation is None else operation[0],),
            ).fetchall()
        )
        ledger = connection.execute(
            "SELECT COUNT(*), COALESCE(MAX(replays), 0), MAX(action) "
            "FROM sandbox_calendar_effects WHERE operation_id = ?",
            (None if operation is None else operation[0],),
        ).fetchone()
        loop = connection.execute(
            "SELECT version, phase, execution_claim_owner, execution_claim_expires_at "
            "FROM autonomous_career_loops WHERE run_id = ?",
            (run_id,),
        ).fetchone()
        return operation, event, attempts, ledger, loop
    finally:
        database.close()


def test_candidate_interview_recovers_after_os_process_dies_post_calendar_commit(tmp_path):
    """Recover the same approved operation without replaying a committed calendar effect."""
    context = multiprocessing.get_context("spawn")
    database_path = str(tmp_path / "candidate-interview-process-crash.sqlite")
    user_id = "candidate-process-restart"
    event_id = "interview-event-process-restart"
    job = Job.create(
        job_id="job-process-restart",
        title="Logistics Coordinator",
        company=Company("company-process-restart", "Acme Logistics"),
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
            run_id="interview-process-restart",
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
    finally:
        runtime.close()

    parent_pipe, child_pipe = context.Pipe(duplex=False)
    process = context.Process(
        target=_crash_worker,
        args=(database_path, user_id, run_id, child_pipe),
    )
    process.start()
    child_pipe.close()
    try:
        child_pid = parent_pipe.recv()
        process.join(timeout=30)
        if process.is_alive():
            process.terminate()
            process.join()
        assert child_pid != os.getpid()
        assert process.exitcode == 73
    finally:
        parent_pipe.close()
        if process.is_alive():
            process.terminate()
            process.join()

    before_recovery = _calendar_durable_snapshot(database_path, run_id, event_id)
    operation, event, attempts, ledger, loop = before_recovery
    assert operation is not None and operation[1] == "in_progress"
    operation_id = operation[0]
    assert event == ("proposed", 1, None, operation_id)
    assert attempts == ("success",)
    assert ledger == (1, 0, "accept")
    assert loop is not None and loop[1] == "interview_accept"
    assert loop[2] is not None and loop[3] is not None

    # A killed worker cannot release its lease. Expire only this temporary test
    # lease so the next process can exercise the documented recovery entry point.
    database = SQLiteDatabase(database_path)
    try:
        database.connection.execute(
            "UPDATE autonomous_career_loops SET execution_claim_expires_at = ? "
            "WHERE run_id = ? AND execution_claim_owner IS NOT NULL",
            ("1970-01-01T00:00:00+00:00", run_id),
        )
        database.connection.execute(
            "UPDATE external_action_operations SET execution_lease_expires_at = ?, "
            "updated_at = ? WHERE operation_id = ?",
            (
                "1970-01-01T00:00:00+00:00",
                "1970-01-01T00:00:00+00:00",
                operation_id,
            ),
        )
        database.connection.commit()
    finally:
        database.close()

    restarted = composition.RuntimeCandidateApp(
        database_path=database_path,
        jobs=(),
        resolve_bearer=lambda token: user_id if token == "valid" else None,
    )
    status_path = "/v1/candidate/runs/{}/status".format(run_id)
    continue_path = "/v1/candidate/runs/{}/continue".format(run_id)
    reconciliation_path = (
        "/v1/candidate/runs/{}/interview-reconciliation".format(run_id)
    )
    provider_event_id = "fake-" + event_id
    try:
        (status, _), recovered = _request(
            restarted, method="POST", path=continue_path
        )
        assert status == "200 OK"
        assert recovered == {
            "run_id": run_id,
            "phase": "interview_reconciliation",
        }

        (status, _), observed = _request(
            restarted, method="GET", path=status_path
        )
        assert status == "200 OK"
        assert observed["phase"] == "interview_reconciliation"

        (status, _), rejected = _request(
            restarted,
            method="POST",
            path=reconciliation_path,
            body={
                "schema_version": 1,
                "state_version": observed["state_version"],
                "completed": False,
            },
        )
        assert status == "409 Conflict"
        assert rejected == {"error": "approval_conflict"}
        assert (
            _calendar_durable_snapshot(database_path, run_id, event_id)
            == (
                (operation_id, "reconciliation_required"),
                event,
                attempts,
                ledger,
                (
                    observed["state_version"],
                    "interview_reconciliation",
                    None,
                    None,
                ),
            )
        )

        (status, _), resolved = _request(
            restarted,
            method="POST",
            path=reconciliation_path,
            body={
                "schema_version": 1,
                "state_version": observed["state_version"],
                "completed": True,
                "provider_event_id": provider_event_id,
            },
        )
        assert status == "200 OK"
        assert resolved == {"run_id": run_id, "phase": "complete"}
    finally:
        restarted.close()

    final = _calendar_durable_snapshot(database_path, run_id, event_id)
    assert final[0] == (operation_id, "succeeded")
    assert final[1] == ("accepted", 2, provider_event_id, None)
    assert final[2] == attempts == ("success",)
    assert final[3] == ledger == (1, 0, "accept")
    assert final[4] is not None
    assert final[4][1] == "complete"
    assert final[4][2:] == (None, None)
