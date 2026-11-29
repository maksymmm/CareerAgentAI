from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
import json

import pytest

from career_agent_ai.application.api.candidate_communication_api import (
    CandidateCommunicationWSGIApp,
    candidate_communication_openapi_document,
)
from career_agent_ai.application.communication import CommunicationMessage, CommunicationService, MessageDirection
from career_agent_ai.application.communication.communication_adapter import PreDeliveryCommunicationError
from career_agent_ai.application.storage.sqlite_candidate_communication import SQLiteCandidateCommunicationStore
from career_agent_ai.application.storage.sqlite_communication_repository import SQLiteCommunicationRepository
from career_agent_ai.application.storage.sqlite_external_action_repository import SQLiteExternalActionOperationRepository
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.external_actions import ExternalActionService
from career_agent_ai.application.external_actions.external_action_operation import ExternalActionStatus
from career_agent_ai.application.storage.sqlite_sandbox_communication_provider import (
    SQLiteSandboxCommunicationProvider,
    SandboxCommunicationOutcome,
)

PREFIX = "/v1/candidate/communications"


def build_app(path, plan=None):
    database = SQLiteDatabase(str(path))
    SQLiteCommunicationRepository(database)
    SQLiteSandboxCommunicationProvider(database, plan)
    SQLiteCandidateCommunicationStore(database)
    database.close()
    return CandidateCommunicationWSGIApp(
        database_path=str(path),
        resolve_bearer=lambda token: {
            "candidate-token": "candidate-1",
            "other-token": "candidate-2",
        }.get(token),
        sandbox_outcome_plan=plan,
    )


def request(app, method, path, *, body=None, token="candidate-token", query=""):
    raw = b"" if body is None else json.dumps(body, separators=(",", ":")).encode("utf-8")
    captured = {}

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = headers

    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "QUERY_STRING": query,
        "CONTENT_LENGTH": str(len(raw)),
        "CONTENT_TYPE": "application/json" if body is not None else "",
        "HTTP_AUTHORIZATION": "" if token is None else f"Bearer {token}",
        "wsgi.input": BytesIO(raw),
    }
    payload = b"".join(app(environ, start_response))
    return captured["status"], dict(captured["headers"]), (
        json.loads(payload.decode("utf-8")) if payload else None
    )


def import_inbound(app):
    return request(
        app, "POST", f"{PREFIX}/import",
        body={
            "schema_version": 1,
            "message_id": "inbound-1",
            "thread_id": "thread-1",
            "sender": "recruiter@example.test",
            "subject": "Interview invitation",
            "body": "Would Tuesday work for a conversation?",
        },
    )


def create_reply(app):
    return request(
        app, "POST", f"{PREFIX}/reply-drafts",
        body={
            "schema_version": 1,
            "reply_id": "reply-1",
            "parent_message_id": "inbound-1",
            "subject": "Re: Interview invitation",
            "body": "Thank you. Tuesday works for me.",
        },
    )


def approve(app, preview, *, token="candidate-token"):
    return request(
        app, "POST", f"{PREFIX}/reply-drafts/approve", token=token,
        body={
            "schema_version": 1,
            "reply_id": preview["reply_id"],
            "state_version": preview["state_version"],
            "action_fingerprint": preview["action_fingerprint"],
        },
    )


def execution_body(preview, *, confirm_send=True):
    return {
        "schema_version": 1,
        "reply_id": preview["reply_id"],
        "state_version": preview["state_version"],
        "action_fingerprint": preview["action_fingerprint"],
        "confirm_send": confirm_send,
    }


def operation_id(owner, reply_id, fingerprint):
    material = f"candidate-reply-execution-v1:{owner}:{reply_id}:{fingerprint}"
    return "candidate-reply-" + sha256(material.encode("utf-8")).hexdigest()


def counts(path, operation=None):
    database = SQLiteDatabase.open_read_only(str(path))
    try:
        connection = database.connection
        result = {
            "intents": connection.execute(
                "SELECT COUNT(*) FROM sandbox_communication_intents"
            ).fetchone()[0],
            "attempts": connection.execute(
                "SELECT COUNT(*) FROM sandbox_communication_attempts"
            ).fetchone()[0],
            "deliveries": connection.execute(
                "SELECT COUNT(*) FROM sandbox_communication_deliveries"
            ).fetchone()[0],
        }
        if operation is not None:
            result["replays"] = connection.execute(
                "SELECT replays FROM sandbox_communication_deliveries WHERE operation_id = ?",
                (operation,),
            ).fetchone()[0] if result["deliveries"] else 0
            result["operation_status"] = connection.execute(
                "SELECT status FROM external_action_operations WHERE operation_id = ?",
                (operation,),
            ).fetchone()[0]
        return result
    finally:
        database.close()


def reconcile(app, preview, *, delivered):
    return request(
        app, "POST", f"{PREFIX}/reply-drafts/reconcile",
        body={
            "schema_version": 1,
            "reply_id": preview["reply_id"],
            "state_version": preview["state_version"],
            "action_fingerprint": preview["action_fingerprint"],
            "delivered": delivered,
            "confirm_outcome": True,
        },
    )


def test_approved_reply_executes_once_and_survives_restart(tmp_path):
    path = tmp_path / "candidate.sqlite"
    app = build_app(path)
    assert import_inbound(app)[0] == "201 Created"
    _, _, draft = create_reply(app)
    _, _, approved = approve(app, draft)
    assert approved["status"] == "approved"
    assert approved["state_version"] == 2

    body = execution_body(approved)
    status, _, delivered = request(
        app, "POST", f"{PREFIX}/reply-drafts/execute", body=body
    )
    assert status == "200 OK"
    assert delivered["status"] == "delivered"
    assert delivered["reply"]["direction"] == "outbound"
    assert delivered["reply"]["in_reply_to"] == "inbound-1"
    operation = operation_id("candidate-1", "reply-1", approved["action_fingerprint"])
    assert delivered["operation_id"] == operation
    assert counts(path, operation) == {
        "intents": 1, "attempts": 1, "deliveries": 1,
        "replays": 0, "operation_status": "succeeded",
    }

    restarted = build_app(path)
    status, _, restored = request(
        restarted, "GET", f"{PREFIX}/reply-drafts/execution",
        query=f"reply_id=reply-1&action_fingerprint={approved['action_fingerprint']}",
    )
    assert status == "200 OK"
    assert restored == delivered

    status, _, duplicate = request(
        restarted, "POST", f"{PREFIX}/reply-drafts/execute", body=body
    )
    assert status == "200 OK"
    assert duplicate == delivered
    assert counts(path, operation) == {
        "intents": 1, "attempts": 1, "deliveries": 1,
        "replays": 0, "operation_status": "succeeded",
    }


def test_execution_requires_exact_current_approval_and_a_second_confirmation(tmp_path):
    path = tmp_path / "candidate.sqlite"
    app = build_app(path)
    import_inbound(app)
    _, _, draft = create_reply(app)

    status, _, rejected = request(
        app, "POST", f"{PREFIX}/reply-drafts/execute",
        body=execution_body(draft),
    )
    assert status == "409 Conflict"
    assert rejected == {"error": "reply_preview_conflict"}
    assert counts(path) == {"intents": 0, "attempts": 0, "deliveries": 0}

    _, _, approved = approve(app, draft)
    status, _, rejected = request(
        app, "POST", f"{PREFIX}/reply-drafts/execute",
        body=execution_body(approved, confirm_send=False),
    )
    assert status == "400 Bad Request"
    assert rejected == {"error": "invalid_request"}
    assert counts(path) == {"intents": 0, "attempts": 0, "deliveries": 0}


def test_no_effect_recovery_invalidates_old_approval_and_reuses_same_operation(tmp_path):
    path = tmp_path / "candidate.sqlite"

    def plan(_key, attempt):
        return (
            SandboxCommunicationOutcome.NO_EFFECT
            if attempt == 1 else SandboxCommunicationOutcome.SUCCESS
        )

    app = build_app(path, plan)
    import_inbound(app)
    _, _, draft = create_reply(app)
    _, _, approved = approve(app, draft)
    operation = operation_id("candidate-1", "reply-1", approved["action_fingerprint"])

    status, _, failed = request(
        app, "POST", f"{PREFIX}/reply-drafts/execute",
        body=execution_body(approved),
    )
    assert status == "409 Conflict"
    assert failed == {"error": "reply_reapproval_required"}
    assert counts(path, operation) == {
        "intents": 1, "attempts": 1, "deliveries": 0,
        "replays": 0, "operation_status": "prepared",
    }

    status, _, reset = request(
        app, "GET", f"{PREFIX}/reply-drafts", query="reply_id=reply-1"
    )
    assert status == "200 OK"
    assert reset["status"] == "draft"
    assert reset["state_version"] == approved["state_version"] + 1

    _, _, reapproved = approve(app, reset)
    assert reapproved["status"] == "approved"
    assert reapproved["state_version"] == reset["state_version"] + 1
    status, _, delivered = request(
        app, "POST", f"{PREFIX}/reply-drafts/execute",
        body=execution_body(reapproved),
    )
    assert status == "200 OK"
    assert delivered["status"] == "delivered"
    assert delivered["operation_id"] == operation
    assert counts(path, operation) == {
        "intents": 1, "attempts": 2, "deliveries": 1,
        "replays": 0, "operation_status": "succeeded",
    }


def test_timeout_after_effect_requires_provider_evidence_reconciliation(tmp_path):
    path = tmp_path / "candidate.sqlite"

    def plan(_key, _attempt):
        return SandboxCommunicationOutcome.TIMEOUT_AFTER_EFFECT

    app = build_app(path, plan)
    import_inbound(app)
    _, _, draft = create_reply(app)
    _, _, approved = approve(app, draft)
    operation = operation_id("candidate-1", "reply-1", approved["action_fingerprint"])

    status, _, pending = request(
        app, "POST", f"{PREFIX}/reply-drafts/execute",
        body=execution_body(approved),
    )
    assert status == "202 Accepted"
    assert pending["status"] == "reconciliation_required"
    assert counts(path, operation) == {
        "intents": 1, "attempts": 1, "deliveries": 1,
        "replays": 0, "operation_status": "reconciliation_required",
    }

    restarted = build_app(path, plan)
    status, _, pending = request(
        restarted, "GET", f"{PREFIX}/reply-drafts/execution",
        query=f"reply_id=reply-1&action_fingerprint={approved['action_fingerprint']}",
    )
    assert status == "200 OK"
    assert pending["status"] == "reconciliation_required"

    status, _, resolved = reconcile(restarted, approved, delivered=True)
    assert status == "200 OK"
    assert resolved["status"] == "delivered"
    assert resolved["reply"]["direction"] == "outbound"
    assert counts(path, operation) == {
        "intents": 1, "attempts": 1, "deliveries": 1,
        "replays": 0, "operation_status": "succeeded",
    }


def test_no_effect_reconciliation_requires_fresh_approval_before_retry(tmp_path):
    path = tmp_path / "candidate.sqlite"

    def plan(_key, attempt):
        return (
            SandboxCommunicationOutcome.INTERRUPTED_BEFORE_EFFECT
            if attempt == 1 else SandboxCommunicationOutcome.SUCCESS
        )

    app = build_app(path, plan)
    import_inbound(app)
    _, _, draft = create_reply(app)
    _, _, approved = approve(app, draft)
    operation = operation_id("candidate-1", "reply-1", approved["action_fingerprint"])

    status, _, pending = request(
        app, "POST", f"{PREFIX}/reply-drafts/execute",
        body=execution_body(approved),
    )
    assert status == "202 Accepted"
    assert pending["status"] == "reconciliation_required"

    status, _, reset = reconcile(app, approved, delivered=False)
    assert status == "200 OK"
    assert reset["status"] == "reapproval_required"
    assert reset["preview"]["status"] == "draft"
    assert reset["preview"]["state_version"] == approved["state_version"] + 1

    _, _, reapproved = approve(app, reset["preview"])
    status, _, delivered = request(
        app, "POST", f"{PREFIX}/reply-drafts/execute",
        body=execution_body(reapproved),
    )
    assert status == "200 OK"
    assert delivered["status"] == "delivered"
    assert delivered["operation_id"] == operation
    assert counts(path, operation) == {
        "intents": 1, "attempts": 2, "deliveries": 1,
        "replays": 0, "operation_status": "succeeded",
    }


def test_concurrent_approved_reply_submissions_have_one_provider_effect(tmp_path):
    path = tmp_path / "candidate.sqlite"
    app = build_app(path)
    import_inbound(app)
    _, _, draft = create_reply(app)
    _, _, approved = approve(app, draft)
    body = execution_body(approved)
    apps = [build_app(path), build_app(path)]

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(
            lambda candidate_app: request(
                candidate_app, "POST", f"{PREFIX}/reply-drafts/execute", body=body
            ),
            apps,
        ))

    assert all(
        result[0] in {"200 OK", "202 Accepted"} for result in results
    ), [(result[0], result[2]) for result in results]
    operation = operation_id("candidate-1", "reply-1", approved["action_fingerprint"])
    state = counts(path, operation)
    assert state["intents"] == 1
    assert state["attempts"] == 1
    assert state["deliveries"] == 1
    assert state["operation_status"] == "succeeded"


def _mark_reply_operation_in_progress(path, approved, *, stale):
    database = SQLiteDatabase(str(path))
    repository = SQLiteCommunicationRepository(database)
    provider = SQLiteSandboxCommunicationProvider(database)
    operations = SQLiteExternalActionOperationRepository(database)
    service = ExternalActionService(
        operations, CommunicationService.action_adapter(provider, repository)
    )
    operation = operation_id("candidate-1", "reply-1", approved["action_fingerprint"])
    service.prepare(
        operation, "communication.reply",
        {"message_id": "reply-1", "parent_message_id": "inbound-1"},
    )
    operations.transition(
        operation, ExternalActionStatus.PREPARED, ExternalActionStatus.IN_PROGRESS
    )
    if stale:
        updated = (datetime.now(timezone.utc) - timedelta(seconds=301)).isoformat()
        database.connection.execute(
            "UPDATE external_action_operations SET updated_at = ? WHERE operation_id = ?",
            (updated, operation),
        )
        database.connection.commit()
    database.close()
    return operation


def test_live_in_progress_reply_is_not_reconciled_or_replayed(tmp_path):
    path = tmp_path / "candidate.sqlite"
    app = build_app(path)
    import_inbound(app)
    _, _, draft = create_reply(app)
    _, _, approved = approve(app, draft)
    operation = _mark_reply_operation_in_progress(path, approved, stale=False)

    status, _, pending = reconcile(app, approved, delivered=False)
    assert status == "202 Accepted"
    assert pending["status"] == "in_progress"
    assert counts(path, operation) == {
        "intents": 0, "attempts": 0, "deliveries": 0,
        "replays": 0, "operation_status": "in_progress",
    }


def test_stale_in_progress_reply_promotes_to_evidence_reconciliation_without_replay(tmp_path):
    path = tmp_path / "candidate.sqlite"
    app = build_app(path)
    import_inbound(app)
    _, _, draft = create_reply(app)
    _, _, approved = approve(app, draft)
    operation = _mark_reply_operation_in_progress(path, approved, stale=True)

    status, _, reset = reconcile(app, approved, delivered=False)
    assert status == "200 OK"
    assert reset["status"] == "reapproval_required"
    assert reset["preview"]["status"] == "draft"
    assert counts(path, operation) == {
        "intents": 0, "attempts": 0, "deliveries": 0,
        "replays": 0, "operation_status": "prepared",
    }


def test_false_no_effect_attestation_cannot_clear_a_confirmed_delivery(tmp_path):
    path = tmp_path / "candidate.sqlite"
    app = build_app(
        path, lambda _key, _attempt: SandboxCommunicationOutcome.TIMEOUT_AFTER_EFFECT
    )
    import_inbound(app)
    _, _, draft = create_reply(app)
    _, _, approved = approve(app, draft)
    operation = operation_id("candidate-1", "reply-1", approved["action_fingerprint"])
    status, _, pending = request(
        app, "POST", f"{PREFIX}/reply-drafts/execute", body=execution_body(approved)
    )
    assert status == "202 Accepted"
    assert pending["status"] == "reconciliation_required"

    status, _, rejected = reconcile(app, approved, delivered=False)
    assert status == "409 Conflict"
    assert rejected == {"error": "reply_execution_conflict"}
    assert counts(path, operation) == {
        "intents": 1, "attempts": 1, "deliveries": 1,
        "replays": 0, "operation_status": "reconciliation_required",
    }
    status, _, preview = request(
        app, "GET", f"{PREFIX}/reply-drafts", query="reply_id=reply-1"
    )
    assert status == "200 OK"
    assert preview["state_version"] == approved["state_version"]
    assert preview["status"] == "approved"


def test_parent_change_after_preview_blocks_execution_before_provider_intent(tmp_path):
    path = tmp_path / "candidate.sqlite"
    app = build_app(path)
    import_inbound(app)
    _, _, draft = create_reply(app)
    _, _, approved = approve(app, draft)

    database = SQLiteDatabase(str(path))
    database.connection.execute(
        "UPDATE communication_messages SET body = ? WHERE message_id = ?",
        ("Changed after approval.", "inbound-1"),
    )
    database.connection.commit()
    database.close()

    status, _, rejected = request(
        app, "POST", f"{PREFIX}/reply-drafts/execute",
        body=execution_body(approved),
    )
    assert status == "409 Conflict"
    assert rejected == {"error": "reply_preview_conflict"}
    assert counts(path) == {"intents": 0, "attempts": 0, "deliveries": 0}


def test_sandbox_provider_rechecks_exact_parent_snapshot_under_write_lock(tmp_path):
    path = tmp_path / "provider.sqlite"
    database = SQLiteDatabase(str(path))
    provider = SQLiteSandboxCommunicationProvider(database)
    parent = CommunicationMessage(
        message_id="inbound-1", thread_id="thread-1",
        sender="recruiter@example.test", recipient="candidate-1",
        subject="Interview", body="Original parent",
        direction=MessageDirection.INBOUND,
        created_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
    )
    reply = CommunicationMessage(
        message_id="reply-1", thread_id="thread-1",
        sender="candidate-1", recipient="recruiter@example.test",
        subject="Re: Interview", body="Tuesday works",
        direction=MessageDirection.DRAFT,
        created_at=datetime(2026, 1, 3, tzinfo=timezone.utc),
        in_reply_to="inbound-1",
    )
    provider.seed_inbound(parent)
    provider.draft(reply)
    repository = SQLiteCommunicationRepository(database)
    repository.save(parent)
    repository.save(reply)
    database.close()

    writer = SQLiteDatabase(str(path))
    writer.connection.execute(
        "UPDATE communication_messages SET body = ? WHERE message_id = ?",
        ("Concurrent parent update", "inbound-1"),
    )
    writer.connection.commit()
    writer.close()

    database = SQLiteDatabase(str(path))
    provider = SQLiteSandboxCommunicationProvider(database)
    with pytest.raises(PreDeliveryCommunicationError):
        provider.reply("operation-1", parent, reply)
    assert database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_communication_intents"
    ).fetchone()[0] == 0
    assert database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_communication_attempts"
    ).fetchone()[0] == 0
    assert database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_communication_deliveries"
    ).fetchone()[0] == 0
    database.close()


def test_candidate_reply_execution_openapi_is_strict_and_owner_authenticated(tmp_path):
    document = candidate_communication_openapi_document()
    execute = document["paths"][f"{PREFIX}/reply-drafts/execute"]["post"]
    schema = execute["requestBody"]["content"]["application/json"]["schema"]
    assert schema["additionalProperties"] is False
    assert schema["properties"]["confirm_send"]["const"] is True
    reconcile_schema = document["paths"][f"{PREFIX}/reply-drafts/reconcile"]["post"][
        "requestBody"
    ]["content"]["application/json"]["schema"]
    assert reconcile_schema["additionalProperties"] is False
    assert document["paths"][f"{PREFIX}/reply-drafts/execution"]["get"]["security"] == [
        {"bearerAuth": []}
    ]

    path = tmp_path / "not-created.sqlite"
    app = CandidateCommunicationWSGIApp(
        database_path=str(path), resolve_bearer=lambda _token: None
    )
    status, headers, response = request(
        app, "GET", f"{PREFIX}/reply-drafts/execution",
        token="invalid-token",
        query="reply_id=reply-1&action_fingerprint=" + "a" * 64,
    )
    assert status == "401 Unauthorized"
    assert headers["WWW-Authenticate"] == "Bearer"
    assert response == {"error": "unauthorized"}
    assert not path.exists()

def test_execution_lookup_rejects_duplicate_and_unknown_query_fields_before_storage(tmp_path):
    path = tmp_path / "not-created.sqlite"
    app = CandidateCommunicationWSGIApp(
        database_path=str(path),
        resolve_bearer=lambda token: "candidate-1" if token == "candidate-token" else None,
    )
    fingerprint = "a" * 64
    invalid_queries = (
        f"reply_id=reply-1&reply_id=reply-2&action_fingerprint={fingerprint}",
        f"reply_id=reply-1&action_fingerprint={fingerprint}&extra=1",
    )
    for query in invalid_queries:
        status, _, response = request(
            app, "GET", f"{PREFIX}/reply-drafts/execution", query=query
        )
        assert status == "400 Bad Request"
        assert response == {"error": "invalid_request"}
    assert not path.exists()


def test_execution_request_does_not_reinitialize_existing_schemas(tmp_path, monkeypatch):
    path = tmp_path / "candidate.sqlite"
    app = build_app(path)
    import_inbound(app)
    _, _, draft = create_reply(app)
    _, _, approved = approve(app, draft)

    def unexpected_schema_write(*_args, **_kwargs):
        pytest.fail("Execution hot path must not initialize or mutate provider schemas.")

    monkeypatch.setattr(SQLiteCandidateCommunicationStore, "_create_schema", unexpected_schema_write)
    monkeypatch.setattr(SQLiteCommunicationRepository, "_create_schema", unexpected_schema_write)
    monkeypatch.setattr(SQLiteSandboxCommunicationProvider, "_create_schema", unexpected_schema_write)
    monkeypatch.setattr(SQLiteExternalActionOperationRepository, "_create_schema", unexpected_schema_write)

    status, _, result = request(
        app, "POST", f"{PREFIX}/reply-drafts/execute", body=execution_body(approved)
    )
    assert status == "200 OK"
    assert result["status"] == "delivered"
