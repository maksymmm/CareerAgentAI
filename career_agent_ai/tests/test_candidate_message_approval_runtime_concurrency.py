from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from io import BytesIO
import json
from threading import Event

from career_agent_ai.application.career.autonomous_loop_models import (
    CareerLoopPhase,
    CareerLoopRequest,
)
from career_agent_ai.application.communication import MessageDirection
from career_agent_ai.application.external_actions import ExternalActionStatus
from career_agent_ai.application.jobs.company import Company
from career_agent_ai.application.jobs.job import Job
from career_agent_ai.application.jobs.location import Location
from career_agent_ai.application.runtime.composition import RuntimeCandidateApp
from career_agent_ai.application.storage.sqlite_career_loop_repository import (
    SQLiteCareerLoopRepository,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_sandbox_communication_provider import (
    SandboxCommunicationOutcome,
    SQLiteSandboxCommunicationProvider,
)

OWNER = "candidate-message-runtime-race"
TOKEN = "candidate-message-runtime-race-token"
RUN_ID = "candidate-message-runtime-race"
NOW = datetime(2026, 11, 10, 9, 0, tzinfo=timezone.utc)


def _request(app, path: str, *, method: str = "GET", body=None):
    """Call one authenticated WSGI route and decode its JSON response."""
    encoded = b"" if body is None else json.dumps(body).encode("utf-8")
    statuses = []
    response = b"".join(
        app(
            {
                "REQUEST_METHOD": method,
                "PATH_INFO": path,
                "QUERY_STRING": "",
                "CONTENT_TYPE": "application/json",
                "CONTENT_LENGTH": str(len(encoded)),
                "HTTP_AUTHORIZATION": "Bearer " + TOKEN,
                "wsgi.input": BytesIO(encoded),
            },
            lambda status, headers: statuses.append((status, headers)),
        )
    )
    return statuses[0], json.loads(response)


def _runtime(path, jobs: tuple[Job, ...]) -> RuntimeCandidateApp:
    """Build one request-local runtime for the synthetic candidate."""
    return RuntimeCandidateApp(
        database_path=str(path),
        jobs=jobs,
        resolve_bearer=lambda token: OWNER if token == TOKEN else None,
    )


def _message_evidence(path):
    """Read durable mailbox and external-action evidence without writing."""
    database = SQLiteDatabase.open_read_only(str(path))
    try:
        intents = database.connection.execute(
            "SELECT operation_id, fingerprint FROM sandbox_communication_intents "
            "ORDER BY operation_id"
        ).fetchall()
        attempts = database.connection.execute(
            "SELECT operation_id, attempt_no, outcome "
            "FROM sandbox_communication_attempts ORDER BY operation_id, attempt_no"
        ).fetchall()
        deliveries = database.connection.execute(
            "SELECT operation_id, fingerprint, message_id, action, replays "
            "FROM sandbox_communication_deliveries ORDER BY operation_id"
        ).fetchall()
        operations = database.connection.execute(
            "SELECT action_type, status FROM external_action_operations ORDER BY action_type"
        ).fetchall()
        messages = database.connection.execute(
            "SELECT message_id, direction FROM communication_messages ORDER BY message_id"
        ).fetchall()
        provider_messages = database.connection.execute(
            "SELECT message_id, direction FROM sandbox_communication_messages ORDER BY message_id"
        ).fetchall()
        return intents, attempts, deliveries, operations, messages, provider_messages
    finally:
        database.close()


def test_duplicate_candidate_message_approval_is_fenced_across_runtime_instances(
    tmp_path, monkeypatch
):
    """A stale duplicate HTTP approval cannot deliver the same message twice."""
    database_path = tmp_path / "candidate-message-runtime-concurrency.sqlite"
    jobs = (
        Job.create(
            job_id="candidate-message-runtime-job",
            title="Logistics Coordinator",
            company=Company("candidate-message-runtime-company", "Sandbox Logistics"),
            location=Location("Germany", "Karlsruhe"),
            description="logistics coordination",
            created_at=NOW,
        ),
    )
    request = CareerLoopRequest(
        user_id=OWNER,
        keyword="logistics",
        candidate_profile="Experienced logistics professional.",
        location="Karlsruhe",
        sender="candidate@example.test",
        recipient="recruiter@example.test",
        message_subject="Logistics coordinator application",
        message_body="Hello, I would like to discuss this opportunity.",
    )
    first_runtime = _runtime(database_path, jobs)
    second_runtime = _runtime(database_path, jobs)
    provider_entered = Event()
    release_provider = Event()
    provider_calls = []
    try:
        started = first_runtime.start(request, run_id=RUN_ID)
        assert started.phase is CareerLoopPhase.APPLICATION_APPROVAL
        run_id = started.run_id
        approval_path = f"/v1/candidate/runs/{run_id}/approval"
        status_path = f"/v1/candidate/runs/{run_id}/status"

        (prompt_status, _), application_prompt = _request(first_runtime, approval_path)
        assert prompt_status == "200 OK"
        application_submission = {
            "schema_version": 1,
            "run_id": run_id,
            "state_version": application_prompt["state_version"],
            "action_fingerprint": application_prompt["action_fingerprint"],
            "decision": "approve",
        }
        (application_status, _), application_result = _request(
            first_runtime,
            approval_path,
            method="POST",
            body=application_submission,
        )
        assert application_status[0] == "200 OK"
        assert application_result == {
            "run_id": run_id,
            "phase": CareerLoopPhase.MESSAGE_APPROVAL.value,
        }

        (message_prompt_status, _), message_prompt = _request(
            first_runtime, approval_path
        )
        assert message_prompt_status == "200 OK"
        assert "message" in message_prompt["title"].casefold()
        message_submission = {
            "schema_version": 1,
            "run_id": run_id,
            "state_version": message_prompt["state_version"],
            "action_fingerprint": message_prompt["action_fingerprint"],
            "decision": "approve",
        }

        original_deliver = SQLiteSandboxCommunicationProvider._deliver

        def blocked_deliver(provider, action, operation_id, message):
            provider_calls.append((action, operation_id))
            if len(provider_calls) == 1:
                provider_entered.set()
                if not release_provider.wait(timeout=10):
                    raise TimeoutError(
                        "The test did not release the sandbox mailbox provider."
                    )
            return original_deliver(provider, action, operation_id, message)

        monkeypatch.setattr(
            SQLiteSandboxCommunicationProvider, "_deliver", blocked_deliver
        )

        with ThreadPoolExecutor(max_workers=1) as executor:
            first = executor.submit(
                _request,
                first_runtime,
                approval_path,
                method="POST",
                body=message_submission,
            )
            try:
                assert provider_entered.wait(timeout=10)
                duplicate_status, duplicate_result = _request(
                    second_runtime,
                    approval_path,
                    method="POST",
                    body=message_submission,
                )
                assert duplicate_status[0] == "409 Conflict"
                assert duplicate_result == {"error": "approval_conflict"}
                assert len(provider_calls) == 1
            finally:
                release_provider.set()
            first_status, first_result = first.result(timeout=15)

        assert first_status[0] == "200 OK"
        assert first_result == {
            "run_id": run_id,
            "phase": CareerLoopPhase.COMPLETE.value,
        }
        assert len(provider_calls) == 1
    finally:
        release_provider.set()
        first_runtime.close()
        second_runtime.close()

    restarted = _runtime(database_path, jobs)
    try:
        (status, _), snapshot = _request(restarted, status_path)
        assert status == "200 OK"
        assert snapshot["phase"] == CareerLoopPhase.COMPLETE.value
        assert snapshot["terminal"] is True
        assert snapshot["waiting_for_human"] is False
    finally:
        restarted.close()

    database = SQLiteDatabase(database_path)
    try:
        state = SQLiteCareerLoopRepository(database).get(run_id)
        assert state is not None
        assert state.phase is CareerLoopPhase.COMPLETE
    finally:
        database.close()

    intents, attempts, deliveries, operations, messages, provider_messages = (
        _message_evidence(database_path)
    )
    assert len(intents) == 1
    assert len(attempts) == 1
    operation_id, attempt_no, outcome = attempts[0]
    assert attempt_no == 1
    assert outcome == SandboxCommunicationOutcome.SUCCESS.value
    assert len(deliveries) == 1
    delivery_operation_id, fingerprint, message_id, action, replays = deliveries[0]
    assert delivery_operation_id == operation_id
    assert action == "send"
    assert replays == 0
    assert operations == [
        ("application.submit", ExternalActionStatus.SUCCEEDED.value),
        ("communication.send", ExternalActionStatus.SUCCEEDED.value),
    ]
    assert messages == [(message_id, MessageDirection.OUTBOUND.value)]
    assert provider_messages == [(message_id, MessageDirection.OUTBOUND.value)]
    assert provider_calls == [("send", operation_id)]
