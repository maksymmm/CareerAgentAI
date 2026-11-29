from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
from datetime import datetime, timezone

import pytest

from career_agent_ai.application.api.candidate_communication_api import (
    CandidateCommunicationWSGIApp,
    candidate_communication_openapi_document,
)
from career_agent_ai.application.storage.sqlite_candidate_communication import (
    SQLiteCandidateCommunicationStore,
)
from career_agent_ai.application.storage.sqlite_communication_repository import (
    SQLiteCommunicationRepository,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_sandbox_communication_provider import (
    SQLiteSandboxCommunicationProvider,
)
from career_agent_ai.application.communication import CommunicationMessage, MessageDirection


PREFIX = "/v1/candidate/communications"


def build_app(path):
    database = SQLiteDatabase(str(path))
    SQLiteCommunicationRepository(database)
    SQLiteSandboxCommunicationProvider(database)
    SQLiteCandidateCommunicationStore(database)
    database.close()
    return CandidateCommunicationWSGIApp(
        database_path=str(path),
        resolve_bearer=lambda token: {
            "candidate-token": "candidate-1",
            "other-token": "candidate-2",
        }.get(token),
        fallback=lambda environ, start_response: CandidateCommunicationWSGIApp._respond(
            start_response, "404 Not Found", {"error": "not_found"}
        ),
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


def import_inbound(app, *, message_id="inbound-1", token="candidate-token"):
    return request(
        app,
        "POST",
        f"{PREFIX}/import",
        token=token,
        body={
            "schema_version": 1,
            "message_id": message_id,
            "thread_id": "thread-1",
            "sender": "recruiter@example.test",
            "subject": "Interview invitation",
            "body": "Would Tuesday work for a conversation?",
        },
    )


def create_reply(app, *, reply_id="reply-1", token="candidate-token"):
    return request(
        app,
        "POST",
        f"{PREFIX}/reply-drafts",
        token=token,
        body={
            "schema_version": 1,
            "reply_id": reply_id,
            "parent_message_id": "inbound-1",
            "subject": "Re: Interview invitation",
            "body": "Thank you. Tuesday works for me.",
        },
    )


def request_raw(app, method, path, raw, *, token="candidate-token", query="",
                content_type="application/json"):
    captured = {}

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = headers

    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "QUERY_STRING": query,
        "CONTENT_LENGTH": str(len(raw)),
        "CONTENT_TYPE": content_type,
        "HTTP_AUTHORIZATION": "" if token is None else f"Bearer {token}",
        "wsgi.input": BytesIO(raw),
    }
    payload = b"".join(app(environ, start_response))
    return captured["status"], dict(captured["headers"]), (
        json.loads(payload.decode("utf-8")) if payload else None
    )


def database_counts(path):
    database = SQLiteDatabase.open_read_only(str(path))
    try:
        connection = database.connection
        return {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in (
                "sandbox_communication_intents",
                "sandbox_communication_attempts",
                "sandbox_communication_deliveries",
            )
        }
    finally:
        database.close()


def test_candidate_inbox_import_is_synthetic_owner_scoped_and_has_no_delivery(tmp_path):
    path = tmp_path / "candidate.sqlite"
    app = build_app(path)

    status, headers, imported = import_inbound(app)
    assert status == "201 Created"
    assert headers["Cache-Control"] == "no-store"
    assert imported["message"]["direction"] == "inbound"
    assert imported["message"]["recipient"] == "candidate-1"
    assert database_counts(path) == {
        "sandbox_communication_intents": 0,
        "sandbox_communication_attempts": 0,
        "sandbox_communication_deliveries": 0,
    }

    status, _, page = request(app, "GET", f"{PREFIX}/messages")
    assert status == "200 OK"
    assert [item["message_id"] for item in page["items"]] == ["inbound-1"]

    status, _, foreign_page = request(
        app, "GET", f"{PREFIX}/messages", token="other-token"
    )
    assert status == "200 OK"
    assert foreign_page["items"] == []
    assert foreign_page["next_cursor"] is None


def test_candidate_reply_draft_is_previewed_and_version_bound_approval_is_durable(tmp_path):
    path = tmp_path / "candidate.sqlite"
    app = build_app(path)
    assert import_inbound(app)[0] == "201 Created"

    status, headers, preview = create_reply(app)
    assert status == "201 Created"
    assert headers["Cache-Control"] == "no-store"
    assert preview["status"] == "draft"
    assert preview["state_version"] == 1
    assert preview["parent"]["direction"] == "inbound"
    assert preview["reply"]["direction"] == "draft"
    assert preview["reply"]["sender"] == preview["parent"]["recipient"]
    assert preview["reply"]["recipient"] == preview["parent"]["sender"]
    fingerprint = preview["action_fingerprint"]
    assert len(fingerprint) == 64
    assert database_counts(path) == {
        "sandbox_communication_intents": 0,
        "sandbox_communication_attempts": 0,
        "sandbox_communication_deliveries": 0,
    }

    status, _, stale = request(
        app,
        "POST",
        f"{PREFIX}/reply-drafts/approve",
        body={
            "schema_version": 1,
            "reply_id": "reply-1",
            "state_version": 2,
            "action_fingerprint": fingerprint,
        },
    )
    assert status == "409 Conflict"
    assert stale["error"] == "reply_preview_conflict"

    approval_body = {
        "schema_version": 1,
        "reply_id": "reply-1",
        "state_version": 1,
        "action_fingerprint": fingerprint,
    }
    status, _, approved = request(
        app, "POST", f"{PREFIX}/reply-drafts/approve", body=approval_body
    )
    assert status == "200 OK"
    assert approved["status"] == "approved"
    assert approved["state_version"] == 2

    status, _, duplicate = request(
        app,
        "POST",
        f"{PREFIX}/reply-drafts/approve",
        body={
            "schema_version": 1,
            "reply_id": "reply-1",
            "state_version": 2,
            "action_fingerprint": fingerprint,
        },
    )
    assert status == "200 OK"
    assert duplicate == approved
    assert database_counts(path) == {
        "sandbox_communication_intents": 0,
        "sandbox_communication_attempts": 0,
        "sandbox_communication_deliveries": 0,
    }


def test_reply_preview_survives_runtime_restart_and_remains_owner_scoped(tmp_path):
    path = tmp_path / "candidate.sqlite"
    app = build_app(path)
    import_inbound(app)
    _, _, preview = create_reply(app)
    approved = request(
        app,
        "POST",
        f"{PREFIX}/reply-drafts/approve",
        body={
            "schema_version": 1,
            "reply_id": "reply-1",
            "state_version": 1,
            "action_fingerprint": preview["action_fingerprint"],
        },
    )[2]
    assert approved["status"] == "approved"

    restarted = build_app(path)
    status, _, restored = request(
        restarted,
        "GET",
        f"{PREFIX}/reply-drafts",
        query="reply_id=reply-1",
    )
    assert status == "200 OK"
    assert restored == approved

    status, _, foreign = request(
        restarted,
        "GET",
        f"{PREFIX}/reply-drafts",
        token="other-token",
        query="reply_id=reply-1",
    )
    assert status == "404 Not Found"
    assert foreign == {"error": "not_found"}


def test_parent_mutation_invalidates_the_exact_reply_preview(tmp_path):
    path = tmp_path / "candidate.sqlite"
    app = build_app(path)
    import_inbound(app)
    _, _, preview = create_reply(app)

    database = SQLiteDatabase(str(path))
    database.connection.execute(
        "UPDATE communication_messages SET body = ? WHERE message_id = ?",
        ("Changed parent after preview.", "inbound-1"),
    )
    database.connection.commit()
    database.close()

    status, _, response = request(
        app,
        "GET",
        f"{PREFIX}/reply-drafts",
        query="reply_id=reply-1",
    )
    assert status == "409 Conflict"
    assert response["error"] == "reply_preview_conflict"
    assert database_counts(path) == {
        "sandbox_communication_intents": 0,
        "sandbox_communication_attempts": 0,
        "sandbox_communication_deliveries": 0,
    }


def test_inbox_and_reply_routes_authenticate_before_opening_storage(tmp_path):
    path = tmp_path / "not-created.sqlite"
    app = CandidateCommunicationWSGIApp(
        database_path=str(path),
        resolve_bearer=lambda _token: None,
    )
    status, headers, response = request(
        app, "GET", f"{PREFIX}/messages", token="invalid-token"
    )
    assert status == "401 Unauthorized"
    assert headers["WWW-Authenticate"] == "Bearer"
    assert response == {"error": "unauthorized"}
    assert not path.exists()


@pytest.mark.parametrize(
    "body",
    [
        {
            "schema_version": 1,
            "message_id": "inbound-1",
            "thread_id": "thread-1",
            "sender": "recruiter@example.test",
            "subject": "Hello",
            "body": "Message",
            "user_id": "attacker",
        },
        {
            "schema_version": 1,
            "message_id": "inbound-1",
            "thread_id": "thread-1",
            "sender": "recruiter@example.test",
            "subject": "Hello",
            "body": "Message",
            "recipient": "attacker@example.test",
        },
        {
            "schema_version": True,
            "message_id": "inbound-1",
            "thread_id": "thread-1",
            "sender": "recruiter@example.test",
            "subject": "Hello",
            "body": "Message",
        },
    ],
)
def test_inbound_import_rejects_identity_bearing_or_malformed_fields(tmp_path, body):
    path = tmp_path / "candidate.sqlite"
    app = build_app(path)
    status, _, response = request(app, "POST", f"{PREFIX}/import", body=body)
    assert status == "400 Bad Request"
    assert response == {"error": "invalid_request"}
    assert database_counts(path) == {
        "sandbox_communication_intents": 0,
        "sandbox_communication_attempts": 0,
        "sandbox_communication_deliveries": 0,
    }


def test_inbox_keyset_pagination_is_bounded_and_stable(tmp_path):
    path = tmp_path / "candidate.sqlite"
    app = build_app(path)
    for message_id in ("inbound-1", "inbound-2", "inbound-3"):
        assert import_inbound(app, message_id=message_id)[0] == "201 Created"

    status, _, first = request(
        app, "GET", f"{PREFIX}/messages", query="limit=2"
    )
    assert status == "200 OK"
    assert [item["message_id"] for item in first["items"]] == ["inbound-1", "inbound-2"]
    assert first["next_cursor"] == "inbound-2"

    status, _, second = request(
        app, "GET", f"{PREFIX}/messages", query="limit=2&after=inbound-2"
    )
    assert status == "200 OK"
    assert [item["message_id"] for item in second["items"]] == ["inbound-3"]
    assert second["next_cursor"] is None


def test_candidate_communication_openapi_documents_strict_owner_scoped_contracts():
    document = candidate_communication_openapi_document()
    import_schema = (
        document["paths"][f"{PREFIX}/import"]["post"]["requestBody"]
        ["content"]["application/json"]["schema"]
    )
    assert import_schema["additionalProperties"] is False
    assert "recipient" not in import_schema["properties"]
    approval = (
        document["paths"][f"{PREFIX}/reply-drafts/approve"]["post"]
        ["requestBody"]["content"]["application/json"]["schema"]
    )
    assert approval["additionalProperties"] is False
    assert approval["properties"]["state_version"]["maximum"] == 2**63 - 1



def test_candidate_communication_rejects_duplicate_json_members_and_excessive_nesting(tmp_path):
    path = tmp_path / "candidate.sqlite"
    app = build_app(path)
    duplicate = (
        b'{"schema_version":1,"message_id":"inbound-1","message_id":"inbound-2",'
        b'"thread_id":"thread-1","sender":"recruiter@example.test",'
        b'"subject":"Hello","body":"Message"}'
    )
    status, _, response = request_raw(
        app, "POST", f"{PREFIX}/import", duplicate
    )
    assert status == "400 Bad Request"
    assert response == {"error": "invalid_request"}

    nested = (
        b'{"schema_version":1,"message_id":"inbound-1","thread_id":"thread-1",'
        b'"sender":"recruiter@example.test","subject":"Hello","body":"Message",'
        b'"extra":' + b"[" * 65 + b"0" + b"]" * 65 + b"}"
    )
    status, _, response = request_raw(
        app, "POST", f"{PREFIX}/import", nested
    )
    assert status == "400 Bad Request"
    assert response == {"error": "invalid_request"}
    assert database_counts(path) == {
        "sandbox_communication_intents": 0,
        "sandbox_communication_attempts": 0,
        "sandbox_communication_deliveries": 0,
    }


def test_candidate_communication_write_requires_json_content_type(tmp_path):
    path = tmp_path / "candidate.sqlite"
    app = build_app(path)
    raw = json.dumps({
        "schema_version": 1,
        "message_id": "inbound-1",
        "thread_id": "thread-1",
        "sender": "recruiter@example.test",
        "subject": "Hello",
        "body": "Message",
    }).encode("utf-8")
    status, _, response = request_raw(
        app, "POST", f"{PREFIX}/import", raw, content_type="text/plain"
    )
    assert status == "415 Unsupported Media Type"
    assert response == {"error": "unsupported_media_type"}
    assert database_counts(path) == {
        "sandbox_communication_intents": 0,
        "sandbox_communication_attempts": 0,
        "sandbox_communication_deliveries": 0,
    }



def test_synthetic_inbound_import_recovers_provider_only_persistence(tmp_path):
    path = tmp_path / "candidate.sqlite"
    app = build_app(path)
    database = SQLiteDatabase(str(path))
    provider = SQLiteSandboxCommunicationProvider(database)
    provider.seed_inbound(
        CommunicationMessage(
            message_id="inbound-1",
            thread_id="thread-1",
            sender="recruiter@example.test",
            recipient="candidate-1",
            subject="Interview invitation",
            body="Would Tuesday work for a conversation?",
            direction=MessageDirection.INBOUND,
            created_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
        )
    )
    database.close()

    status, _, response = import_inbound(app)
    assert status == "201 Created"
    assert response["message"]["created_at"] == "2026-01-02T00:00:00+00:00"
    status, _, page = request(app, "GET", f"{PREFIX}/messages")
    assert status == "200 OK"
    assert [item["message_id"] for item in page["items"]] == ["inbound-1"]


def test_reply_draft_recovers_provider_only_persistence_and_missing_preview_receipt(tmp_path):
    path = tmp_path / "candidate.sqlite"
    app = build_app(path)
    assert import_inbound(app)[0] == "201 Created"

    database = SQLiteDatabase(str(path))
    provider = SQLiteSandboxCommunicationProvider(database)
    provider.draft(
        CommunicationMessage(
            message_id="reply-1",
            thread_id="thread-1",
            sender="candidate-1",
            recipient="recruiter@example.test",
            subject="Re: Interview invitation",
            body="Thank you. Tuesday works for me.",
            direction=MessageDirection.DRAFT,
            created_at=datetime(2026, 1, 3, tzinfo=timezone.utc),
            in_reply_to="inbound-1",
        )
    )
    database.close()

    status, _, preview = create_reply(app)
    assert status == "201 Created"
    assert preview["status"] == "draft"
    assert preview["reply"]["created_at"] == "2026-01-03T00:00:00+00:00"
    assert database_counts(path) == {
        "sandbox_communication_intents": 0,
        "sandbox_communication_attempts": 0,
        "sandbox_communication_deliveries": 0,
    }


def test_repeated_synthetic_import_is_idempotent_for_the_same_owner_and_content(tmp_path):
    path = tmp_path / "candidate.sqlite"
    app = build_app(path)
    first = import_inbound(app)[2]["message"]
    second_status, _, second = import_inbound(app)
    assert second_status == "201 Created"
    assert second["message"] == first



def test_concurrent_reply_approvals_have_one_state_version_winner(tmp_path):
    path = tmp_path / "candidate.sqlite"
    app = build_app(path)
    import_inbound(app)
    _, _, preview = create_reply(app)
    apps = [build_app(path), build_app(path)]
    body = {
        "schema_version": 1,
        "reply_id": "reply-1",
        "state_version": 1,
        "action_fingerprint": preview["action_fingerprint"],
    }
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(
            lambda candidate_app: request(
                candidate_app,
                "POST",
                f"{PREFIX}/reply-drafts/approve",
                body=body,
            ),
            apps,
        ))
    statuses = sorted(result[0] for result in results)
    assert statuses == ["200 OK", "409 Conflict"]
    status, _, current = request(
        app, "GET", f"{PREFIX}/reply-drafts", query="reply_id=reply-1"
    )
    assert status == "200 OK"
    assert current["status"] == "approved"
    assert current["state_version"] == 2
    assert database_counts(path) == {
        "sandbox_communication_intents": 0,
        "sandbox_communication_attempts": 0,
        "sandbox_communication_deliveries": 0,
    }
