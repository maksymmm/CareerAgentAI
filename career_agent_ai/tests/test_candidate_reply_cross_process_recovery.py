from __future__ import annotations

import multiprocessing
from queue import Empty
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
import json
import os

import pytest

from career_agent_ai.application.api.candidate_communication_api import CandidateCommunicationWSGIApp
from career_agent_ai.application.storage.sqlite_candidate_communication import SQLiteCandidateCommunicationStore
from career_agent_ai.application.storage.sqlite_communication_repository import SQLiteCommunicationRepository
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_sandbox_communication_provider import SQLiteSandboxCommunicationProvider

PREFIX = "/v1/candidate/communications"


def _build_app(path):
    database = SQLiteDatabase(str(path))
    SQLiteCommunicationRepository(database)
    SQLiteSandboxCommunicationProvider(database)
    SQLiteCandidateCommunicationStore(database)
    database.close()
    return CandidateCommunicationWSGIApp(
        database_path=str(path),
        resolve_bearer=lambda token: "candidate-1" if token == "candidate-token" else None,
    )


def _request(app, method, path, *, body=None, query=""):
    raw = b"" if body is None else json.dumps(body, separators=(",", ":")).encode("utf-8")
    captured = {}

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = headers

    payload = b"".join(app({
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "QUERY_STRING": query,
        "CONTENT_LENGTH": str(len(raw)),
        "CONTENT_TYPE": "application/json" if body is not None else "",
        "HTTP_AUTHORIZATION": "Bearer candidate-token",
        "wsgi.input": BytesIO(raw),
    }, start_response))
    decoded = json.loads(payload.decode("utf-8")) if payload else None
    return captured["status"], dict(captured["headers"]), decoded


def _prepare_approved_reply(path):
    app = _build_app(path)
    status, _, _ = _request(app, "POST", f"{PREFIX}/import", body={
        "schema_version": 1,
        "message_id": "inbound-1",
        "thread_id": "thread-1",
        "sender": "recruiter@example.test",
        "subject": "Interview invitation",
        "body": "Would Tuesday work for a conversation?",
    })
    assert status == "201 Created"
    status, _, draft = _request(app, "POST", f"{PREFIX}/reply-drafts", body={
        "schema_version": 1,
        "reply_id": "reply-1",
        "parent_message_id": "inbound-1",
        "subject": "Re: Interview invitation",
        "body": "Thank you. Tuesday works for me.",
    })
    assert status == "201 Created"
    status, _, approved = _request(app, "POST", f"{PREFIX}/reply-drafts/approve", body={
        "schema_version": 1,
        "reply_id": draft["reply_id"],
        "state_version": draft["state_version"],
        "action_fingerprint": draft["action_fingerprint"],
    })
    assert status == "200 OK"
    assert approved["status"] == "approved"
    body = {
        "schema_version": 1,
        "reply_id": approved["reply_id"],
        "state_version": approved["state_version"],
        "action_fingerprint": approved["action_fingerprint"],
        "confirm_send": True,
    }
    operation_id = "candidate-reply-" + sha256(
        f"candidate-reply-execution-v1:candidate-1:{approved['reply_id']}:{approved['action_fingerprint']}".encode("utf-8")
    ).hexdigest()
    return app, approved, body, operation_id


def _provider_counts(path, operation_id):
    database = SQLiteDatabase.open_read_only(str(path))
    try:
        connection = database.connection
        delivery = connection.execute(
            "SELECT replays FROM sandbox_communication_deliveries WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
        operation = connection.execute(
            "SELECT status FROM external_action_operations WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
        repository_message = connection.execute(
            "SELECT direction FROM communication_messages WHERE message_id = 'reply-1'"
        ).fetchone()
        provider_message = connection.execute(
            "SELECT direction FROM sandbox_communication_messages WHERE message_id = 'reply-1'"
        ).fetchone()
        return {
            "intents": connection.execute(
                "SELECT COUNT(*) FROM sandbox_communication_intents WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()[0],
            "attempts": connection.execute(
                "SELECT COUNT(*) FROM sandbox_communication_attempts WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()[0],
            "deliveries": connection.execute(
                "SELECT COUNT(*) FROM sandbox_communication_deliveries WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()[0],
            "replays": 0 if delivery is None else delivery[0],
            "operation_status": None if operation is None else operation[0],
            "repository_direction": None if repository_message is None else repository_message[0],
            "provider_direction": None if provider_message is None else provider_message[0],
        }
    finally:
        database.close()


def _execute_reply_process(path, body, block_provider, provider_entered, release_provider, provider_calls, responses):
    original = SQLiteSandboxCommunicationProvider._deliver

    def controlled_deliver(provider, action, operation_id, message, **kwargs):
        provider_calls.put((os.getpid(), action, operation_id))
        if block_provider:
            provider_entered.set()
            if not release_provider.wait(timeout=15):
                raise TimeoutError("The test did not release the sandbox provider.")
        return original(provider, action, operation_id, message, **kwargs)

    SQLiteSandboxCommunicationProvider._deliver = controlled_deliver
    app = CandidateCommunicationWSGIApp(
        database_path=str(path),
        resolve_bearer=lambda token: "candidate-1" if token == "candidate-token" else None,
    )
    status, _, payload = _request(app, "POST", f"{PREFIX}/reply-drafts/execute", body=body)
    responses.put((os.getpid(), status, payload))


def _crash_after_provider_commit_process(path, body, committed):
    original = SQLiteSandboxCommunicationProvider._deliver

    def crash_after_commit(provider, action, operation_id, message, **kwargs):
        original(provider, action, operation_id, message, **kwargs)
        committed.set()
        os._exit(73)

    SQLiteSandboxCommunicationProvider._deliver = crash_after_commit
    app = CandidateCommunicationWSGIApp(
        database_path=str(path),
        resolve_bearer=lambda token: "candidate-1" if token == "candidate-token" else None,
    )
    _request(app, "POST", f"{PREFIX}/reply-drafts/execute", body=body)
    os._exit(74)


def test_two_os_processes_share_one_live_candidate_reply_execution(tmp_path):
    path = tmp_path / "candidate-reply-process-race.sqlite"
    _, approved, body, operation_id = _prepare_approved_reply(path)
    context = multiprocessing.get_context("spawn")
    provider_entered = context.Event()
    release_provider = context.Event()
    provider_calls = context.Queue()
    responses = context.Queue()
    first = context.Process(
        target=_execute_reply_process,
        args=(str(path), body, True, provider_entered, release_provider, provider_calls, responses),
    )
    second = None
    try:
        first.start()
        assert provider_entered.wait(timeout=10)
        second = context.Process(
            target=_execute_reply_process,
            args=(str(path), body, False, provider_entered, release_provider, provider_calls, responses),
        )
        second.start()
        second.join(timeout=15)
        assert not second.is_alive(), "The duplicate runtime did not finish."
        assert second.exitcode == 0
        second_response = responses.get(timeout=5)
        assert second_response[1] == "202 Accepted"
        assert second_response[2]["status"] == "in_progress"
        assert provider_calls.get(timeout=5) == (first.pid, "reply", operation_id)
        with pytest.raises(Empty):
            provider_calls.get(timeout=0.25)
    finally:
        release_provider.set()
        for process in (second, first):
            if process is not None and process.pid is not None:
                process.join(timeout=15)
                if process.is_alive():
                    process.terminate()
                    process.join(timeout=5)
    assert first.exitcode == 0
    first_response = responses.get(timeout=5)
    assert first_response[1] == "200 OK"
    assert first_response[2]["status"] == "delivered"
    assert _provider_counts(path, operation_id) == {
        "intents": 1,
        "attempts": 1,
        "deliveries": 1,
        "replays": 0,
        "operation_status": "succeeded",
        "repository_direction": "outbound",
        "provider_direction": "outbound",
    }
    provider_calls.close()
    responses.close()
    provider_calls.join_thread()
    responses.join_thread()


def test_process_crash_after_reply_effect_recovers_from_provider_evidence_without_replay(tmp_path):
    path = tmp_path / "candidate-reply-crash.sqlite"
    _, approved, body, operation_id = _prepare_approved_reply(path)
    context = multiprocessing.get_context("spawn")
    committed = context.Event()
    worker = context.Process(
        target=_crash_after_provider_commit_process,
        args=(str(path), body, committed),
    )
    try:
        worker.start()
        worker.join(timeout=15)
        assert not worker.is_alive(), "The provider worker did not terminate."
        assert worker.exitcode == 73
        assert committed.is_set()
    finally:
        if worker.pid is not None:
            if worker.is_alive():
                worker.terminate()
            worker.join(timeout=5)

    assert _provider_counts(path, operation_id) == {
        "intents": 1,
        "attempts": 1,
        "deliveries": 1,
        "replays": 0,
        "operation_status": "in_progress",
        "repository_direction": "draft",
        "provider_direction": "outbound",
    }

    restarted = _build_app(path)
    query = f"reply_id={approved['reply_id']}&action_fingerprint={approved['action_fingerprint']}"
    status, _, pending = _request(
        restarted, "GET", f"{PREFIX}/reply-drafts/execution", query=query
    )
    assert status == "200 OK"
    assert pending["status"] == "in_progress"

    database = SQLiteDatabase(str(path))
    stale_time = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
    database.connection.execute(
        "UPDATE external_action_operations SET updated_at = ? WHERE operation_id = ?",
        (stale_time, operation_id),
    )
    database.connection.commit()
    database.close()

    status, _, resolved = _request(
        restarted,
        "POST",
        f"{PREFIX}/reply-drafts/reconcile",
        body={
            "schema_version": 1,
            "reply_id": approved["reply_id"],
            "state_version": approved["state_version"],
            "action_fingerprint": approved["action_fingerprint"],
            "delivered": True,
            "confirm_outcome": True,
        },
    )
    assert status == "200 OK"
    assert resolved["status"] == "delivered"
    assert resolved["reply"]["direction"] == "outbound"
    assert _provider_counts(path, operation_id) == {
        "intents": 1,
        "attempts": 1,
        "deliveries": 1,
        "replays": 0,
        "operation_status": "succeeded",
        "repository_direction": "outbound",
        "provider_direction": "outbound",
    }
