"""Separate-process acceptance for read-only withdrawal recovery during a live provider claim."""

from __future__ import annotations

import json
import multiprocessing
import queue
import sqlite3
import time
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


def _serve_recovery_process(
    database_path,
    role,
    ready_queue,
    stop_event,
    provider_entered,
    release_provider,
    reader_authenticated,
    reader_plan_called,
    writer_plan_calls,
):
    """Host one isolated candidate runtime and its own SQLite provider connection."""

    expected_operation_id = CandidateEmployerApplicationWithdrawalService.operation_id_for(
        USER_ID, APPLICATION_ID
    )

    def resolve_bearer(token):
        if role == "reader" and token == "valid":
            reader_authenticated.set()
        return USER_ID if token == "valid" else None

    def outcome_plan(operation_id, attempt_no):
        if role == "writer":
            with writer_plan_calls.get_lock():
                writer_plan_calls.value += 1
            if operation_id != expected_operation_id or attempt_no != 1:
                raise AssertionError("The writer received an unexpected withdrawal operation.")
            provider_entered.set()
            if not release_provider.wait(timeout=25):
                raise TimeoutError("The test did not release the live provider transaction.")
            return SandboxApplicationWithdrawalOutcome.TIMEOUT_AFTER_EFFECT

        reader_plan_called.set()
        raise AssertionError("Read-only recovery discovery must never invoke the provider.")

    app = None
    server = None
    serving_thread = None
    try:
        app = RuntimeCandidateApp(
            database_path=str(database_path),
            jobs=(),
            resolve_bearer=resolve_bearer,
            withdrawal_outcome_plan=outcome_plan,
        )
        server = make_server("127.0.0.1", 0, app, handler_class=QuietHandler)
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
    """Start a spawned WSGI process and wait for its independent listener."""
    ready_queue = ctx.Queue()
    stop_event = ctx.Event()
    process = ctx.Process(
        target=_serve_recovery_process,
        args=(str(database_path), role, ready_queue, stop_event, *shared),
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
        raise AssertionError("Candidate recovery WSGI process did not become ready.") from exc
    if state != "ready":
        process.join(timeout=1)
        if process.is_alive():
            process.terminate()
            process.join(timeout=10)
        ready_queue.close()
        ready_queue.join_thread()
        raise AssertionError("Candidate recovery process failed to start: " + str(value))
    return process, stop_event, ready_queue, "http://127.0.0.1:" + str(value)


def _post_withdrawal(url):
    payload = json.dumps(_body(), separators=(",", ":")).encode("utf-8")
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


def _get_recoveries(url):
    request = Request(url, headers={"Authorization": "Bearer valid"}, method="GET")
    started = time.monotonic()
    with urlopen(request, timeout=3) as response:
        payload = json.loads(response.read())
        return response.status, dict(response.headers), payload, time.monotonic() - started


def _durable_snapshot(path, operation_id):
    """Read only the committed tracker, operation and provider-ledger state."""
    connection = sqlite3.connect(path, timeout=1)
    try:
        operation = connection.execute(
            "SELECT status FROM external_action_operations WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
        application = connection.execute(
            "SELECT status, version FROM job_applications WHERE application_id = ?",
            (APPLICATION_ID,),
        ).fetchone()
        attempts = connection.execute(
            "SELECT COUNT(*) FROM sandbox_application_withdrawal_attempts "
            "WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()[0]
        effects = connection.execute(
            "SELECT COUNT(*), COALESCE(MAX(replays), 0) "
            "FROM sandbox_application_withdrawal_effects WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
        return {
            "operation_status": None if operation is None else operation[0],
            "application": application,
            "attempts": attempts,
            "effects": effects,
        }
    finally:
        connection.close()


def _stop_process(process, stop_event):
    stop_event.set()
    process.join(timeout=10)
    if process.is_alive():
        process.terminate()
        process.join(timeout=10)


def test_withdrawal_recovery_read_is_nonblocking_and_side_effect_free_during_live_claim(
    tmp_path,
):
    """A second process can read the inbox while the provider holds its write transaction."""
    path = tmp_path / "candidate-withdrawal-live-recovery-read.sqlite"
    _seed_application(path)

    database = SQLiteDatabase(str(path))
    try:
        SQLiteSandboxApplicationWithdrawalProvider(database)
    finally:
        database.close()

    ctx = multiprocessing.get_context("spawn")
    provider_entered = ctx.Event()
    release_provider = ctx.Event()
    reader_authenticated = ctx.Event()
    reader_plan_called = ctx.Event()
    writer_plan_calls = ctx.Value("i", 0)
    shared = (
        provider_entered,
        release_provider,
        reader_authenticated,
        reader_plan_called,
        writer_plan_calls,
    )

    writer_process = reader_process = None
    writer_stop = reader_stop = None
    writer_ready = reader_ready = None
    try:
        writer_process, writer_stop, writer_ready, writer_base = _start_process(
            ctx, path, "writer", shared
        )
        reader_process, reader_stop, reader_ready, reader_base = _start_process(
            ctx, path, "reader", shared
        )
        operation_id = CandidateEmployerApplicationWithdrawalService.operation_id_for(
            USER_ID, APPLICATION_ID
        )

        with ThreadPoolExecutor(max_workers=1) as executor:
            writer_future = executor.submit(
                _post_withdrawal,
                writer_base + "/v1/candidate/application/withdraw-employer",
            )
            assert provider_entered.wait(timeout=15)

            before = _durable_snapshot(path, operation_id)
            assert before == {
                "operation_status": "in_progress",
                "application": ("applied", 2),
                "attempts": 0,
                "effects": (0, 0),
            }

            # The first process is still blocked inside the sandbox provider's
            # BEGIN IMMEDIATE transaction. The second process must complete a
            # query-only owner projection without waiting for provider release.
            status, headers, page, elapsed = _get_recoveries(
                reader_base + "/v1/candidate/withdrawal-recoveries?limit=25"
            )
            assert reader_authenticated.is_set()
            assert status == 200
            assert headers["Cache-Control"] == "no-store"
            assert elapsed < 2.0
            assert page["schema_version"] == 1
            assert page["next_after"] is None
            assert page["items"] == [{
                "application_id": APPLICATION_ID,
                "state_version": 2,
                "application_status": "applied",
                "operation_status": "in_progress",
                "action_kind": "employer_withdrawal",
                "updated_at": page["items"][0]["updated_at"],
            }]
            serialized = json.dumps(page)
            assert operation_id not in serialized
            assert "provider-submission:" not in serialized
            assert "provider-withdrawal:" not in serialized
            assert not reader_plan_called.is_set()
            assert writer_plan_calls.value == 1
            assert _durable_snapshot(path, operation_id) == before

            # Always release the writer before waiting for its HTTP request.
            release_provider.set()
            writer_status, writer_body = writer_future.result(timeout=25)

        assert writer_status == 200
        assert writer_body["application_id"] == APPLICATION_ID
        assert writer_body["status"] == "withdrawn"
        assert writer_body["state_version"] == 3
        assert writer_body["provider_status"] == "confirmed"

        attempts, effects, operation, application = _inspect(path, operation_id)
        assert attempts == (SandboxApplicationWithdrawalOutcome.TIMEOUT_AFTER_EFFECT,)
        assert len(effects) == 1 and effects[0].replays == 0
        assert operation.status is ExternalActionStatus.SUCCEEDED
        assert application.status is JobApplicationStatus.WITHDRAWN
        assert application.version == 3
        assert writer_plan_calls.value == 1
        assert not reader_plan_called.is_set()
    finally:
        release_provider.set()
        if writer_process is not None and writer_stop is not None:
            _stop_process(writer_process, writer_stop)
        if reader_process is not None and reader_stop is not None:
            _stop_process(reader_process, reader_stop)
        for ready_queue in (writer_ready, reader_ready):
            if ready_queue is not None:
                ready_queue.close()
                ready_queue.join_thread()

    assert writer_process.exitcode == 0
    assert reader_process.exitcode == 0
