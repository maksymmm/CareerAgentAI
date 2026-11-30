"""Cross-process recovery after a provider effect and failed terminal ledger writes."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import multiprocessing
import queue
import sqlite3
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from wsgiref.simple_server import WSGIRequestHandler, make_server

from career_agent_ai.application.external_actions import ExternalActionStatus
from career_agent_ai.application.jobs.candidate_employer_application_withdrawal_service import (
    CandidateEmployerApplicationWithdrawalService,
)
from career_agent_ai.application.jobs.job_application_status import JobApplicationStatus
from career_agent_ai.application.runtime.composition import RuntimeCandidateApp
from career_agent_ai.application.storage.sqlite_sandbox_withdrawal_provider import (
    SandboxApplicationWithdrawalOutcome,
)
from career_agent_ai.tests.test_candidate_employer_withdrawal_workflow import (
    APPLICATION_ID,
    USER_ID,
    _body,
    _inspect,
    _seed_application,
)


class QuietHandler(WSGIRequestHandler):
    """Suppress request logs from loopback-only process-isolation servers."""

    def log_message(self, format, *args):
        pass


def _serve_candidate_process(
    database_path,
    role,
    ready_queue,
    stop_event,
    first_plan_calls,
    recovery_plan_calls,
):
    """Serve one independent candidate runtime with a deterministic provider plan."""
    expected_operation_id = CandidateEmployerApplicationWithdrawalService.operation_id_for(
        USER_ID, APPLICATION_ID
    )

    def outcome_plan(operation_id, attempt_no):
        if role == "first":
            with first_plan_calls.get_lock():
                first_plan_calls.value += 1
            if operation_id != expected_operation_id or attempt_no != 1:
                raise AssertionError("Unexpected first-process withdrawal attempt.")
            return SandboxApplicationWithdrawalOutcome.SUCCESS

        with recovery_plan_calls.get_lock():
            recovery_plan_calls.value += 1
        raise AssertionError(
            "Recovery must reconcile the committed effect without another provider call."
        )

    app = None
    server = None
    serving_thread = None
    try:
        app = RuntimeCandidateApp(
            database_path=database_path,
            jobs=(),
            resolve_bearer=lambda token: USER_ID if token == "valid" else None,
            withdrawal_outcome_plan=outcome_plan,
        )
        server = make_server(
            "127.0.0.1",
            0,
            app,
            handler_class=QuietHandler,
        )
        serving_thread = Thread(target=server.serve_forever, daemon=True)
        serving_thread.start()
        ready_queue.put(("ready", server.server_port))
        stop_event.wait(timeout=45)
    except BaseException as exc:
        try:
            ready_queue.put(("error", repr(exc)))
        except Exception:
            pass
        raise
    finally:
        if server is not None:
            if serving_thread is not None and serving_thread.is_alive():
                server.shutdown()
                serving_thread.join(timeout=10)
            server.server_close()
        if app is not None:
            app.close()


def _start_process(ctx, database_path, role, first_plan_calls, recovery_plan_calls):
    """Start one spawned runtime and wait for its authenticated loopback listener."""
    ready_queue = ctx.Queue()
    stop_event = ctx.Event()
    process = ctx.Process(
        target=_serve_candidate_process,
        args=(
            str(database_path),
            role,
            ready_queue,
            stop_event,
            first_plan_calls,
            recovery_plan_calls,
        ),
    )
    process.start()
    try:
        state, value = ready_queue.get(timeout=20)
    except queue.Empty as exc:
        process.join(timeout=1)
        if process.is_alive():
            process.terminate()
            process.join(timeout=10)
        ready_queue.close()
        ready_queue.join_thread()
        raise AssertionError("Candidate withdrawal process did not become ready.") from exc
    if state != "ready":
        process.join(timeout=1)
        if process.is_alive():
            process.terminate()
            process.join(timeout=10)
        ready_queue.close()
        ready_queue.join_thread()
        raise AssertionError("Candidate withdrawal process failed: " + str(value))
    return process, stop_event, ready_queue, "http://127.0.0.1:" + str(value)


def _request(url, *, body):
    """Submit one authenticated candidate approval through the loopback WSGI server."""
    payload = json.dumps(body, separators=(",", ":")).encode("utf-8")
    request = Request(
        url,
        data=payload,
        headers={
            "Authorization": "Bearer valid",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=20) as response:
            return response.status, json.loads(response.read())
    except HTTPError as error:
        return error.code, json.loads(error.read())


def _stop_process(process, stop_event):
    """Stop one runtime cleanly, terminating it only if graceful shutdown stalls."""
    stop_event.set()
    process.join(timeout=10)
    if process.is_alive():
        process.terminate()
        process.join(timeout=10)


def test_provider_effect_recovers_across_processes_after_terminal_writes_fail(tmp_path):
    """A committed provider effect survives failed terminal writes and process restart."""
    path = tmp_path / "candidate-withdrawal-terminal-write-recovery.sqlite"
    _seed_application(path)

    ctx = multiprocessing.get_context("spawn")
    first_plan_calls = ctx.Value("i", 0)
    recovery_plan_calls = ctx.Value("i", 0)
    first_process = recovery_process = None
    first_stop = recovery_stop = None
    first_ready = recovery_ready = None
    operation_id = CandidateEmployerApplicationWithdrawalService.operation_id_for(
        USER_ID, APPLICATION_ID
    )
    trigger_name = "fail_candidate_withdrawal_terminal_writes"
    withdrawal_path = "/v1/candidate/application/withdraw-employer"

    try:
        first_process, first_stop, first_ready, first_base = _start_process(
            ctx, path, "first", first_plan_calls, recovery_plan_calls
        )

        # The runtime has initialized the durable operation table. Abort both the
        # SUCCEEDED write and the conservative RECONCILIATION_REQUIRED fallback,
        # while allowing PREPARED -> IN_PROGRESS and the provider's own ledger commit.
        operation_literal = "'" + operation_id.replace("'", "''") + "'"
        with sqlite3.connect(path) as connection:
            connection.execute(
                f"""
                CREATE TRIGGER {trigger_name}
                BEFORE UPDATE OF status ON external_action_operations
                WHEN OLD.operation_id = {operation_literal}
                  AND OLD.status = 'in_progress'
                  AND NEW.status IN ('succeeded', 'reconciliation_required')
                BEGIN
                    SELECT RAISE(ABORT, 'injected terminal ledger write failure');
                END
                """
            )

        failed_status, failed_body = _request(
            first_base + withdrawal_path,
            body=_body(),
        )
        assert failed_status == 500
        assert failed_body == {"error": "internal_error"}
        assert first_plan_calls.value == 1

        # Stop the first OS process before changing durable metadata, modelling a
        # process loss after the sandbox provider committed but before the action
        # lifecycle could persist either terminal or reconciliation status.
        _stop_process(first_process, first_stop)
        assert first_process.exitcode == 0

        attempts, effects, operation, application = _inspect(path, operation_id)
        assert attempts == (SandboxApplicationWithdrawalOutcome.SUCCESS,)
        assert len(effects) == 1 and effects[0].replays == 0
        assert operation.status is ExternalActionStatus.IN_PROGRESS
        assert application.status is JobApplicationStatus.APPLIED
        assert application.version == 2

        with sqlite3.connect(path) as connection:
            claim = connection.execute(
                "SELECT submission_claim_operation_id, submission_claim_owner_id "
                "FROM job_applications WHERE application_id = ?",
                (APPLICATION_ID,),
            ).fetchone()
        assert claim == (operation_id, USER_ID)

        # Remove the injected storage fault and age only the in-progress operation
        # beyond the service's five-minute live-call grace. The next process must
        # classify it as ambiguous, verify PRESENT evidence, and never call provider.
        stale_updated_at = (
            datetime.now(timezone.utc) - timedelta(minutes=6)
        ).isoformat()
        with sqlite3.connect(path) as connection:
            connection.execute(f"DROP TRIGGER {trigger_name}")
            connection.execute(
                "UPDATE external_action_operations SET updated_at = ? "
                "WHERE operation_id = ? AND status = 'in_progress'",
                (stale_updated_at, operation_id),
            )

        recovery_process, recovery_stop, recovery_ready, recovery_base = _start_process(
            ctx, path, "recovery", first_plan_calls, recovery_plan_calls
        )
        recovered_status, recovered_body = _request(
            recovery_base + withdrawal_path,
            body=_body(),
        )
        assert recovered_status == 200
        assert recovered_body["application_id"] == APPLICATION_ID
        assert recovered_body["status"] == "withdrawn"
        assert recovered_body["state_version"] == 3
        assert recovered_body["provider_status"] == "confirmed"

        # A terminal replay is read-only and still cannot reach the recovery provider.
        replay_status, replay_body = _request(
            recovery_base + withdrawal_path,
            body=_body(state_version=3),
        )
        assert replay_status == 200
        assert replay_body == recovered_body
        assert first_plan_calls.value == 1
        assert recovery_plan_calls.value == 0

        attempts, effects, operation, application = _inspect(path, operation_id)
        assert attempts == (SandboxApplicationWithdrawalOutcome.SUCCESS,)
        assert len(effects) == 1 and effects[0].replays == 0
        assert operation.status is ExternalActionStatus.SUCCEEDED
        assert application.status is JobApplicationStatus.WITHDRAWN
        assert application.version == 3
        assert operation_id in application.external_action_operation_ids
        assert application.timeline[-1].metadata["provider_withdrawal_confirmed"] is True

        with sqlite3.connect(path) as connection:
            claim = connection.execute(
                "SELECT submission_claim_operation_id, submission_claim_owner_id "
                "FROM job_applications WHERE application_id = ?",
                (APPLICATION_ID,),
            ).fetchone()
        assert claim == (None, None)
    finally:
        if first_process is not None and first_stop is not None:
            _stop_process(first_process, first_stop)
        if recovery_process is not None and recovery_stop is not None:
            _stop_process(recovery_process, recovery_stop)
        for ready_queue in (first_ready, recovery_ready):
            if ready_queue is not None:
                ready_queue.close()
                ready_queue.join_thread()

    assert first_process.exitcode == 0
    assert recovery_process.exitcode == 0
