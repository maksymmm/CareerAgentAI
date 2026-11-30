"""Separate-process acceptance for candidate employer-withdrawal idempotency."""

from __future__ import annotations

import json
import multiprocessing
import queue
import sqlite3
from concurrent.futures import ThreadPoolExecutor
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
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_external_action_repository import (
    SQLiteExternalActionOperationRepository,
)
from career_agent_ai.application.storage.sqlite_sandbox_withdrawal_provider import (
    SandboxApplicationWithdrawalOutcome,
    SQLiteSandboxApplicationWithdrawalProvider,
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


def _serve_candidate_withdrawal_process(
    database_path,
    role,
    ready_queue,
    stop_event,
    provider_entered,
    release_provider,
    second_authenticated,
    second_observed_in_progress,
    second_plan_called,
    first_plan_calls,
):
    """Run one independent candidate runtime and SQLite provider in a spawned process."""
    expected_operation_id = CandidateEmployerApplicationWithdrawalService.operation_id_for(
        USER_ID, APPLICATION_ID
    )

    if role == "second":
        original_get = SQLiteExternalActionOperationRepository.get

        def observe_operation(repository, operation_id):
            operation = original_get(repository, operation_id)
            if (
                operation_id == expected_operation_id
                and operation is not None
                and operation.status is ExternalActionStatus.IN_PROGRESS
            ):
                second_observed_in_progress.set()
            return operation

        SQLiteExternalActionOperationRepository.get = observe_operation

    def resolve_bearer(token):
        if role == "second" and token == "valid":
            second_authenticated.set()
        return USER_ID if token == "valid" else None

    def outcome_plan(operation_id, attempt_no):
        if role == "first":
            with first_plan_calls.get_lock():
                first_plan_calls.value += 1
            if operation_id != expected_operation_id or attempt_no != 1:
                raise AssertionError(
                    "The first process received an unexpected withdrawal operation."
                )
            provider_entered.set()
            if not release_provider.wait(timeout=25):
                raise TimeoutError(
                    "The test did not release the first withdrawal provider process."
                )
            return SandboxApplicationWithdrawalOutcome.TIMEOUT_AFTER_EFFECT

        second_plan_called.set()
        raise AssertionError(
            "The second process must not execute a duplicate withdrawal provider plan."
        )

    app = None
    server = None
    serving_thread = None
    try:
        app = RuntimeCandidateApp(
            database_path=database_path,
            jobs=(),
            resolve_bearer=resolve_bearer,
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


def _start_process(ctx, database_path, role, shared):
    """Start one spawned candidate process and wait for its loopback listener."""
    ready_queue = ctx.Queue()
    stop_event = ctx.Event()
    process = ctx.Process(
        target=_serve_candidate_withdrawal_process,
        args=(
            str(database_path),
            role,
            ready_queue,
            stop_event,
            *shared,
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
        raise AssertionError(
            "Candidate employer-withdrawal WSGI process did not become ready."
        ) from exc
    if state != "ready":
        process.join(timeout=1)
        if process.is_alive():
            process.terminate()
            process.join(timeout=10)
        ready_queue.close()
        ready_queue.join_thread()
        raise AssertionError(
            "Candidate employer-withdrawal process failed to start: " + str(value)
        )
    return process, stop_event, ready_queue, "http://127.0.0.1:" + str(value)


def _request(url, *, body):
    """Send one authenticated candidate withdrawal approval over loopback HTTP."""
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
    """Stop one candidate process and fail closed if it cannot exit cleanly."""
    stop_event.set()
    process.join(timeout=10)
    if process.is_alive():
        process.terminate()
        process.join(timeout=10)


def test_candidate_employer_withdrawal_is_single_winner_across_processes(tmp_path):
    """Two spawned runtimes share one durable provider effect and terminal result."""
    path = tmp_path / "candidate-withdrawal-separate-processes.sqlite"
    _seed_application(path)

    # Initialize the provider schema before spawning so both request processes only
    # exercise the established durable operation/evidence contract.
    database = SQLiteDatabase(str(path))
    try:
        SQLiteSandboxApplicationWithdrawalProvider(database)
    finally:
        database.close()

    ctx = multiprocessing.get_context("spawn")
    provider_entered = ctx.Event()
    release_provider = ctx.Event()
    second_authenticated = ctx.Event()
    second_observed_in_progress = ctx.Event()
    second_plan_called = ctx.Event()
    first_plan_calls = ctx.Value("i", 0)
    shared = (
        provider_entered,
        release_provider,
        second_authenticated,
        second_observed_in_progress,
        second_plan_called,
        first_plan_calls,
    )

    first_process = second_process = None
    first_stop = second_stop = None
    first_ready = second_ready = None
    try:
        first_process, first_stop, first_ready, first_base = _start_process(
            ctx, path, "first", shared
        )
        second_process, second_stop, second_ready, second_base = _start_process(
            ctx, path, "second", shared
        )
        operation_id = CandidateEmployerApplicationWithdrawalService.operation_id_for(
            USER_ID, APPLICATION_ID
        )
        withdrawal_path = "/v1/candidate/application/withdraw-employer"

        with ThreadPoolExecutor(max_workers=2) as executor:
            first_future = executor.submit(
                _request,
                first_base + withdrawal_path,
                body=_body(),
            )
            assert provider_entered.wait(timeout=15)

            second_future = executor.submit(
                _request,
                second_base + withdrawal_path,
                body=_body(),
            )
            assert second_authenticated.wait(timeout=15)
            assert second_observed_in_progress.wait(timeout=15)

            # The second operating-system process has read the exact durable live
            # operation while the first provider callback is still held.
            release_provider.set()
            first_result = first_future.result(timeout=25)
            second_result = second_future.result(timeout=25)

        results = (first_result, second_result)
        assert all(status in {200, 409} for status, _ in results)
        successful_bodies = [body for status, body in results if status == 200]
        assert successful_bodies
        for status, body in results:
            if status == 409:
                assert body == {"error": "approval_conflict"}
            else:
                assert body == successful_bodies[0]

        # A terminal replay through the second process is read-only and does not
        # invoke either process's provider outcome plan again.
        replay_status, replay_body = _request(
            second_base + withdrawal_path,
            body=_body(state_version=3),
        )
        assert replay_status == 200
        assert replay_body == successful_bodies[0]
        assert replay_body["application_id"] == APPLICATION_ID
        assert replay_body["status"] == "withdrawn"
        assert replay_body["state_version"] == 3
        assert replay_body["provider_status"] == "confirmed"

        assert first_plan_calls.value == 1
        assert not second_plan_called.is_set()

        attempts, effects, operation, application = _inspect(path, operation_id)
        assert attempts == (SandboxApplicationWithdrawalOutcome.TIMEOUT_AFTER_EFFECT,)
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
        release_provider.set()
        if first_process is not None and first_stop is not None:
            _stop_process(first_process, first_stop)
        if second_process is not None and second_stop is not None:
            _stop_process(second_process, second_stop)
        for ready_queue in (first_ready, second_ready):
            if ready_queue is not None:
                ready_queue.close()
                ready_queue.join_thread()

    assert first_process.exitcode == 0
    assert second_process.exitcode == 0
