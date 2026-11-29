"""Authenticated owner-scoped candidate inbox and reply-preview API."""

from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Mapping
from urllib.parse import parse_qsl

from career_agent_ai.application.communication import (
    CommunicationMessage,
    CommunicationService,
    MessageDirection,
)
from career_agent_ai.application.communication.communication_adapter import (
    CommunicationReconciliationEvidenceError,
    DeliveryEvidenceState,
)
from career_agent_ai.application.communication.models import (
    sanitize_header_text,
    sanitize_text,
    validate_identifier,
)
from career_agent_ai.application.external_actions import ExternalActionService
from career_agent_ai.application.storage.sqlite_candidate_communication import (
    CandidateCommunicationConflictError,
    SQLiteCandidateCommunicationStore,
)
from career_agent_ai.application.storage.sqlite_communication_repository import (
    SQLiteCommunicationRepository,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_external_action_repository import (
    SQLiteExternalActionOperationRepository,
)
from career_agent_ai.application.storage.sqlite_sandbox_communication_provider import (
    SQLiteSandboxCommunicationProvider,
)


class UnsupportedCandidateCommunicationMediaType(ValueError):
    """Raised when a candidate communication write uses a non-JSON content type."""


class CandidateCommunicationWSGIApp:
    """Serve sandbox inbox/reply-preview routes and delegate all other candidate routes."""

    MAX_BODY_BYTES = 180_000
    MAX_JSON_DEPTH = 64
    PREFIX = "/v1/candidate/communications"

    def __init__(
        self,
        *,
        database_path: str,
        resolve_bearer: Callable[[str], str | None],
        fallback: Callable[[Mapping[str, Any], Callable], Iterable[bytes]] | None = None,
        sandbox_outcome_plan=None,
    ) -> None:
        if not isinstance(database_path, str) or not database_path:
            raise ValueError("database_path must be non-empty text.")
        if not callable(resolve_bearer):
            raise TypeError("resolve_bearer must be callable.")
        self._database_path = database_path
        self._resolve_bearer = resolve_bearer
        self._fallback = fallback
        self._sandbox_outcome_plan = sandbox_outcome_plan

    def __call__(self, environ: Mapping[str, Any], start_response) -> Iterable[bytes]:
        path = str(environ.get("PATH_INFO", ""))
        if not path.startswith(self.PREFIX):
            if self._fallback is not None:
                return self._fallback(environ, start_response)
            return self._respond(start_response, "404 Not Found", {"error": "not_found"})

        raw_method = environ.get("REQUEST_METHOD")
        method = raw_method if isinstance(raw_method, str) else ""
        if not method or not method.isascii() or not method.isalpha() or not method.isupper():
            return self._respond(
                start_response, "405 Method Not Allowed",
                {"error": "method_not_allowed"}, [("Allow", "GET, POST")],
            )

        routes = {
            f"{self.PREFIX}/messages": {"GET"},
            f"{self.PREFIX}/import": {"POST"},
            f"{self.PREFIX}/reply-drafts": {"GET", "POST"},
            f"{self.PREFIX}/reply-drafts/approve": {"POST"},
            f"{self.PREFIX}/reply-drafts/execute": {"POST"},
            f"{self.PREFIX}/reply-drafts/execution": {"GET"},
            f"{self.PREFIX}/reply-drafts/reconcile": {"POST"},
        }
        allowed = routes.get(path)
        if allowed is None:
            return self._respond(start_response, "404 Not Found", {"error": "not_found"})
        if method not in allowed:
            return self._respond(
                start_response, "405 Method Not Allowed",
                {"error": "method_not_allowed"}, [("Allow", ", ".join(sorted(allowed)))],
            )

        authorization = str(environ.get("HTTP_AUTHORIZATION", ""))
        scheme, separator, credentials = authorization.partition(" ")
        token = credentials.strip() if separator and scheme.casefold() == "bearer" else ""
        try:
            user_id = self._resolve_bearer(token) if token else None
        except Exception:
            return self._respond(
                start_response, "500 Internal Server Error", {"error": "internal_error"}
            )
        if not user_id:
            return self._respond(
                start_response, "401 Unauthorized", {"error": "unauthorized"},
                [("WWW-Authenticate", "Bearer")],
            )
        try:
            owner = validate_identifier(user_id, "user_id")
            if owner != user_id:
                raise ValueError("Authenticated user identity is not canonical.")
            if method == "GET" and path.endswith("/messages"):
                limit, after = self._message_query(environ)
                database = SQLiteDatabase.open_read_only(self._database_path)
                try:
                    store = SQLiteCandidateCommunicationStore(database, initialize=False)
                    result = store.list_messages(owner, limit=limit, after=after)
                finally:
                    database.close()
                return self._respond(start_response, "200 OK", result)

            if method == "GET" and path.endswith("/reply-drafts"):
                reply_id = self._single_query_value(environ, "reply_id")
                database = SQLiteDatabase.open_read_only(self._database_path)
                try:
                    store = SQLiteCandidateCommunicationStore(database, initialize=False)
                    result = store.get_reply_preview(owner, reply_id)
                finally:
                    database.close()
                return self._respond(start_response, "200 OK", result)

            if method == "GET" and path.endswith("/reply-drafts/execution"):
                reply_id, action_fingerprint = self._execution_query(environ)
                return self._get_reply_execution(
                    owner, reply_id, action_fingerprint, start_response
                )

            if path.endswith("/import"):
                self._require_json_content_type(environ)
                payload = self._read_json(environ)
                message_id, thread_id, sender, subject, body = self._import_payload(payload)
                database = SQLiteDatabase(self._database_path)
                try:
                    store = SQLiteCandidateCommunicationStore(database)
                    repository = SQLiteCommunicationRepository(database)
                    provider = SQLiteSandboxCommunicationProvider(
                        database, self._sandbox_outcome_plan
                    )
                    existing = self._owned_message_or_none(store, owner, message_id)
                    if existing is not None:
                        if not self._same_import(existing, thread_id, sender, owner, subject, body):
                            raise CandidateCommunicationConflictError(
                                "Imported message ID is already bound to different content."
                            )
                        message = existing
                    else:
                        try:
                            message = provider.read(message_id)
                        except KeyError:
                            message = CommunicationMessage(
                                message_id=message_id,
                                thread_id=thread_id,
                                sender=sender,
                                recipient=owner,
                                subject=subject,
                                body=body,
                                direction=MessageDirection.INBOUND,
                                created_at=datetime.now(timezone.utc),
                            )
                            provider.seed_inbound(message)
                        if not self._same_import(
                            message, thread_id, sender, owner, subject, body
                        ):
                            raise CandidateCommunicationConflictError(
                                "Imported message ID is already bound to different content."
                            )
                        repository.save(message)
                        store.bind_message(owner, message.message_id)
                finally:
                    database.close()
                return self._respond(
                    start_response, "201 Created",
                    {"schema_version": 1, "message": SQLiteCandidateCommunicationStore._message_snapshot(message)},
                )

            if method == "POST" and path.endswith("/reply-drafts"):
                self._require_json_content_type(environ)
                payload = self._read_json(environ)
                reply_id, parent_id, subject, body = self._reply_payload(payload)
                database = SQLiteDatabase(self._database_path)
                try:
                    store = SQLiteCandidateCommunicationStore(database)
                    parent = store.get_owned_message(owner, parent_id)
                    if parent.direction != MessageDirection.INBOUND:
                        raise ValueError("A candidate reply must reference an inbound message.")
                    existing = self._owned_message_or_none(store, owner, reply_id)
                    repository = SQLiteCommunicationRepository(database)
                    provider = SQLiteSandboxCommunicationProvider(
                        database, self._sandbox_outcome_plan
                    )
                    operations = SQLiteExternalActionOperationRepository(database)
                    communication = CommunicationService(
                        repository,
                        provider,
                        ExternalActionService(
                            operations,
                            CommunicationService.action_adapter(provider, repository),
                        ),
                        require_provider_evidence=True,
                    )
                    if existing is not None:
                        if not self._same_reply(existing, parent, subject, body):
                            raise CandidateCommunicationConflictError(
                                "Reply ID is already bound to different draft content."
                            )
                        reply = existing
                    else:
                        try:
                            reply = provider.read(reply_id)
                        except KeyError:
                            reply = CommunicationMessage(
                                message_id=reply_id,
                                thread_id=parent.thread_id,
                                sender=parent.recipient,
                                recipient=parent.sender,
                                subject=subject,
                                body=body,
                                direction=MessageDirection.DRAFT,
                                created_at=datetime.now(timezone.utc),
                                in_reply_to=parent.message_id,
                            )
                            communication.create_draft(reply)
                        else:
                            if not self._same_reply(reply, parent, subject, body):
                                raise CandidateCommunicationConflictError(
                                    "Reply ID is already bound to different draft content."
                                )
                            repository.save(reply)
                        store.bind_message(owner, reply.message_id)
                    result = store.create_reply_approval(
                        owner,
                        reply.message_id,
                        parent.message_id,
                        store._message_fingerprint(parent),
                        store._message_fingerprint(reply),
                    )
                finally:
                    database.close()
                return self._respond(start_response, "201 Created", result)

            if path.endswith("/reply-drafts/approve"):
                self._require_json_content_type(environ)
                payload = self._read_json(environ)
                reply_id, state_version, action_fingerprint = self._approval_payload(payload)
                database = SQLiteDatabase(self._database_path)
                try:
                    store = SQLiteCandidateCommunicationStore(database)
                    result = store.approve_reply(
                        owner,
                        reply_id,
                        expected_state_version=state_version,
                        action_fingerprint=action_fingerprint,
                    )
                finally:
                    database.close()
                return self._respond(start_response, "200 OK", result)

            if path.endswith("/reply-drafts/execute"):
                self._require_json_content_type(environ)
                payload = self._read_json(environ)
                execution = self._execution_payload(payload)
                return self._execute_reply(owner, execution, start_response)

            if path.endswith("/reply-drafts/reconcile"):
                self._require_json_content_type(environ)
                payload = self._read_json(environ)
                reconciliation = self._reconciliation_payload(payload)
                return self._reconcile_reply(owner, reconciliation, start_response)

            return self._respond(start_response, "404 Not Found", {"error": "not_found"})
        except (KeyError, PermissionError):
            return self._respond(start_response, "404 Not Found", {"error": "not_found"})
        except UnsupportedCandidateCommunicationMediaType:
            return self._respond(
                start_response, "415 Unsupported Media Type",
                {"error": "unsupported_media_type"},
            )
        except CommunicationReconciliationEvidenceError:
            return self._respond(
                start_response, "409 Conflict", {"error": "reply_execution_conflict"}
            )
        except CandidateCommunicationConflictError:
            return self._respond(
                start_response, "409 Conflict", {"error": "reply_preview_conflict"}
            )
        except (TypeError, ValueError):
            return self._respond(
                start_response, "400 Bad Request", {"error": "invalid_request"}
            )
        except Exception:
            return self._respond(
                start_response, "500 Internal Server Error", {"error": "internal_error"}
            )

    @staticmethod
    def _operation_id(owner: str, reply_id: str, action_fingerprint: str) -> str:
        material = f"candidate-reply-execution-v1:{owner}:{reply_id}:{action_fingerprint}"
        return "candidate-reply-" + hashlib.sha256(material.encode("utf-8")).hexdigest()

    @classmethod
    def _execution_payload(cls, payload: Mapping[str, Any]) -> dict[str, Any]:
        cls._schema_version(payload)
        expected = {
            "schema_version", "reply_id", "state_version", "action_fingerprint", "confirm_send"
        }
        if set(payload) != expected or payload["confirm_send"] is not True:
            raise ValueError("Reply execution requires an exact payload and explicit send confirmation.")
        reply_id = cls._canonical_identifier(payload["reply_id"], "reply_id")
        version = payload["state_version"]
        if type(version) is not int or not 1 <= version <= (2**63 - 1):
            raise ValueError("state_version must be a positive SQLite integer.")
        fingerprint = payload["action_fingerprint"]
        if not isinstance(fingerprint, str) or re.fullmatch(r"[0-9a-f]{64}", fingerprint) is None:
            raise ValueError("action_fingerprint is malformed.")
        return {"reply_id": reply_id, "state_version": version, "action_fingerprint": fingerprint}

    @classmethod
    def _reconciliation_payload(cls, payload: Mapping[str, Any]) -> dict[str, Any]:
        cls._schema_version(payload)
        expected = {
            "schema_version", "reply_id", "state_version", "action_fingerprint",
            "delivered", "confirm_outcome",
        }
        if set(payload) != expected or payload["confirm_outcome"] is not True:
            raise ValueError("Reply reconciliation requires an exact payload and explicit confirmation.")
        reply_id = cls._canonical_identifier(payload["reply_id"], "reply_id")
        version = payload["state_version"]
        if type(version) is not int or not 1 <= version <= (2**63 - 1):
            raise ValueError("state_version must be a positive SQLite integer.")
        fingerprint = payload["action_fingerprint"]
        if not isinstance(fingerprint, str) or re.fullmatch(r"[0-9a-f]{64}", fingerprint) is None:
            raise ValueError("action_fingerprint is malformed.")
        if type(payload["delivered"]) is not bool:
            raise ValueError("delivered must be a boolean.")
        return {
            "reply_id": reply_id, "state_version": version,
            "action_fingerprint": fingerprint, "delivered": payload["delivered"],
        }

    @classmethod
    def _execution_query(cls, environ: Mapping[str, Any]) -> tuple[str, str]:
        query = str(environ.get("QUERY_STRING", ""))
        if len(query) > 1_000 or re.search(r"%(?![0-9A-Fa-f]{2})", query):
            raise ValueError("Query string is malformed or too long.")
        pairs = parse_qsl(
            query,
            keep_blank_values=True,
            strict_parsing=True,
            max_num_fields=2,
            errors="strict",
        )
        values = dict(pairs)
        if len(pairs) != 2 or len(values) != 2 or set(values) != {
            "reply_id", "action_fingerprint"
        }:
            raise ValueError(
                "Execution lookup requires exactly one reply_id and one action_fingerprint."
            )
        reply_id = cls._canonical_identifier(values["reply_id"], "reply_id")
        fingerprint = values["action_fingerprint"]
        if not isinstance(fingerprint, str) or re.fullmatch(r"[0-9a-f]{64}", fingerprint) is None:
            raise ValueError("action_fingerprint is malformed.")
        return reply_id, fingerprint

    @staticmethod
    def _validate_approved_preview(
        preview: Mapping[str, Any], *, state_version: int, action_fingerprint: str
    ) -> None:
        if (
            preview.get("status") != "approved"
            or preview.get("state_version") != state_version
            or preview.get("action_fingerprint") != action_fingerprint
        ):
            raise CandidateCommunicationConflictError(
                "Reply execution does not match the current explicit approval."
            )

    @staticmethod
    def _validate_operation(operation, reply_id: str, parent_id: str) -> None:
        expected = {"message_id": reply_id, "parent_message_id": parent_id}
        if operation.action_type != "communication.reply" or dict(operation.payload) != expected:
            raise CandidateCommunicationConflictError(
                "Durable operation is not bound to the approved reply and parent."
            )

    @staticmethod
    def _execution_snapshot(operation, preview: Mapping[str, Any]) -> dict[str, Any]:
        statuses = {
            "prepared": "prepared",
            "in_progress": "in_progress",
            "reconciliation_required": "reconciliation_required",
            "succeeded": "delivered",
            "failed": "failed",
        }
        status = statuses.get(operation.status.value)
        if status is None:
            raise ValueError("Unknown durable communication operation state.")
        return {
            "schema_version": 1,
            "reply_id": preview["reply_id"],
            "parent_message_id": preview["parent_message_id"],
            "thread_id": preview["thread_id"],
            "state_version": preview["state_version"],
            "action_fingerprint": preview["action_fingerprint"],
            "operation_id": operation.operation_id,
            "status": status,
            "reply": preview["reply"],
        }

    def _get_reply_execution(
        self, owner: str, reply_id: str, action_fingerprint: str, start_response
    ):
        operation_id = self._operation_id(owner, reply_id, action_fingerprint)
        database = SQLiteDatabase.open_read_only(self._database_path)
        try:
            store = SQLiteCandidateCommunicationStore(database, initialize=False)
            preview = store.get_reply_preview(owner, reply_id)
            if preview["action_fingerprint"] != action_fingerprint:
                raise CandidateCommunicationConflictError("Reply fingerprint is stale.")
            operations = SQLiteExternalActionOperationRepository(database, initialize=False)
            operation = operations.get(operation_id)
            if operation is None:
                raise KeyError("Unknown reply execution.")
            self._validate_operation(operation, reply_id, preview["parent_message_id"])
            result = self._execution_snapshot(operation, preview)
        finally:
            database.close()
        return self._respond(start_response, "200 OK", result)

    def _execute_reply(self, owner: str, request: Mapping[str, Any], start_response):
        database = SQLiteDatabase(self._database_path)
        try:
            store = SQLiteCandidateCommunicationStore(database, initialize=False)
            repository = SQLiteCommunicationRepository(database, initialize=False)
            provider = SQLiteSandboxCommunicationProvider(
                database, self._sandbox_outcome_plan, initialize=False
            )
            operations = SQLiteExternalActionOperationRepository(database, initialize=False)
            communication = CommunicationService(
                repository,
                provider,
                ExternalActionService(
                    operations, CommunicationService.action_adapter(provider, repository)
                ),
                require_provider_evidence=True,
            )
            reply_id = request["reply_id"]
            state_version = request["state_version"]
            fingerprint = request["action_fingerprint"]
            operation_id = self._operation_id(owner, reply_id, fingerprint)
            preview = store.get_reply_preview(owner, reply_id)
            if preview["action_fingerprint"] != fingerprint:
                raise CandidateCommunicationConflictError("Reply fingerprint is stale.")
            operation = communication.get_operation(operation_id)
            if operation is not None:
                self._validate_operation(operation, reply_id, preview["parent_message_id"])
                if operation.status.value == "succeeded":
                    if (
                        preview["status"] != "approved"
                        or preview["reply"]["direction"] != "outbound"
                        or operation.result is None
                    ):
                        raise CandidateCommunicationConflictError(
                            "Successful operation does not match the persisted outbound reply."
                        )
                    if operation.result.get("message_id") != reply_id:
                        raise CandidateCommunicationConflictError(
                            "Successful operation references a different reply."
                        )
                    return self._respond(
                        start_response, "200 OK", self._execution_snapshot(operation, preview)
                    )
                self._validate_approved_preview(
                    preview, state_version=state_version, action_fingerprint=fingerprint
                )
                if operation.status.value in {"in_progress", "reconciliation_required"}:
                    return self._respond(
                        start_response, "202 Accepted", self._execution_snapshot(operation, preview)
                    )
                if operation.status.value == "failed":
                    evidence = provider.verify_delivery(operation_id)
                    if evidence.state != DeliveryEvidenceState.ABSENT_CONFIRMED:
                        return self._respond(
                            start_response, "409 Conflict",
                            {"error": "reply_execution_conflict"},
                        )
                    store.reset_reply_approval_for_reapproval(
                        owner, reply_id, expected_state_version=state_version,
                        action_fingerprint=fingerprint,
                    )
                    communication.reopen_failed(operation_id, reply_id)
                    return self._respond(
                        start_response, "409 Conflict", {"error": "reply_reapproval_required"}
                    )
            else:
                self._validate_approved_preview(
                    preview, state_version=state_version, action_fingerprint=fingerprint
                )
            parent = store.get_owned_message(owner, preview["parent_message_id"])
            reply = CommunicationMessage(
                message_id=preview["reply"]["message_id"],
                thread_id=preview["reply"]["thread_id"],
                sender=preview["reply"]["sender"],
                recipient=preview["reply"]["recipient"],
                subject=preview["reply"]["subject"],
                body=preview["reply"]["body"],
                direction=MessageDirection(preview["reply"]["direction"]),
                created_at=datetime.fromisoformat(preview["reply"]["created_at"]),
                in_reply_to=preview["reply"]["in_reply_to"],
            )
            if reply.direction != MessageDirection.DRAFT:
                raise CandidateCommunicationConflictError("Only the approved draft can be executed.")
            communication.reply(
                operation_id, parent.message_id, reply, human_approved=True
            )
            operation = communication.get_operation(operation_id)
            if operation is None:
                raise ValueError("Reply execution did not persist its durable operation.")
            if operation.status.value == "failed":
                evidence = provider.verify_delivery(operation_id)
                if evidence.state == DeliveryEvidenceState.ABSENT_CONFIRMED:
                    store.reset_reply_approval_for_reapproval(
                        owner, reply_id, expected_state_version=state_version,
                        action_fingerprint=fingerprint,
                    )
                    communication.reopen_failed(operation_id, reply_id)
                    return self._respond(
                        start_response, "409 Conflict", {"error": "reply_reapproval_required"}
                    )
                return self._respond(
                    start_response, "409 Conflict", {"error": "reply_execution_conflict"}
                )
            latest = store.get_reply_preview(owner, reply_id)
            result = self._execution_snapshot(operation, latest)
            status = "200 OK" if operation.status.value == "succeeded" else "202 Accepted"
            return self._respond(start_response, status, result)
        finally:
            database.close()

    def _reconcile_reply(self, owner: str, request: Mapping[str, Any], start_response):
        database = SQLiteDatabase(self._database_path)
        try:
            store = SQLiteCandidateCommunicationStore(database, initialize=False)
            repository = SQLiteCommunicationRepository(database, initialize=False)
            provider = SQLiteSandboxCommunicationProvider(
                database, self._sandbox_outcome_plan, initialize=False
            )
            operations = SQLiteExternalActionOperationRepository(database, initialize=False)
            communication = CommunicationService(
                repository,
                provider,
                ExternalActionService(
                    operations, CommunicationService.action_adapter(provider, repository)
                ),
                require_provider_evidence=True,
            )
            reply_id = request["reply_id"]
            state_version = request["state_version"]
            fingerprint = request["action_fingerprint"]
            preview = store.get_reply_preview(owner, reply_id)
            self._validate_approved_preview(
                preview, state_version=state_version, action_fingerprint=fingerprint
            )
            operation_id = self._operation_id(owner, reply_id, fingerprint)
            operation = communication.get_operation(operation_id)
            if operation is None:
                raise KeyError("Unknown reply execution.")
            self._validate_operation(operation, reply_id, preview["parent_message_id"])
            if operation.status.value == "in_progress":
                parent = store.get_owned_message(owner, preview["parent_message_id"])
                reply = CommunicationMessage(
                    message_id=preview["reply"]["message_id"],
                    thread_id=preview["reply"]["thread_id"],
                    sender=preview["reply"]["sender"],
                    recipient=preview["reply"]["recipient"],
                    subject=preview["reply"]["subject"],
                    body=preview["reply"]["body"],
                    direction=MessageDirection(preview["reply"]["direction"]),
                    created_at=datetime.fromisoformat(preview["reply"]["created_at"]),
                    in_reply_to=preview["reply"]["in_reply_to"],
                )
                communication.reply(
                    operation_id, parent.message_id, reply, human_approved=True
                )
                operation = communication.get_operation(operation_id)
                if operation is None:
                    raise ValueError("Reply operation disappeared during recovery.")
                if operation.status.value == "in_progress":
                    current = store.get_reply_preview(owner, reply_id)
                    return self._respond(
                        start_response, "202 Accepted",
                        self._execution_snapshot(operation, current),
                    )
            if operation.status.value == "succeeded":
                current = store.get_reply_preview(owner, reply_id)
                return self._respond(
                    start_response, "200 OK", self._execution_snapshot(operation, current)
                )
            if operation.status.value != "reconciliation_required":
                raise CandidateCommunicationConflictError(
                    "Reply operation is not awaiting provider reconciliation."
                )
            if request["delivered"] is False:
                evidence = provider.verify_delivery(operation_id)
                if evidence.state != DeliveryEvidenceState.ABSENT_CONFIRMED:
                    raise CommunicationReconciliationEvidenceError(
                        "Provider has not confirmed that no reply was delivered."
                    )
                reset = store.reset_reply_approval_for_reapproval(
                    owner, reply_id, expected_state_version=state_version,
                    action_fingerprint=fingerprint,
                )
                communication.resolve_reconciliation(operation_id, delivered=False)
                return self._respond(
                    start_response, "200 OK",
                    {"schema_version": 1, "status": "reapproval_required", "preview": reset},
                )
            communication.resolve_reconciliation(operation_id, delivered=True)
            sent = store.get_reply_preview(owner, reply_id)
            resolved = communication.get_operation(operation_id)
            return self._respond(
                start_response, "200 OK", self._execution_snapshot(resolved, sent)
            )
        finally:
            database.close()

    @staticmethod
    def _owned_message_or_none(store, owner: str, message_id: str):
        try:
            return store.get_owned_message(owner, message_id)
        except KeyError:
            return None

    @staticmethod
    def _same_import(message, thread_id, sender, recipient, subject, body) -> bool:
        return (
            message.direction == MessageDirection.INBOUND
            and message.thread_id == thread_id
            and message.sender == sender
            and message.recipient == recipient
            and message.subject == subject
            and message.body == body
            and message.in_reply_to is None
        )

    @staticmethod
    def _same_reply(message, parent, subject, body) -> bool:
        return (
            message.direction == MessageDirection.DRAFT
            and message.thread_id == parent.thread_id
            and message.sender == parent.recipient
            and message.recipient == parent.sender
            and message.subject == subject
            and message.body == body
            and message.in_reply_to == parent.message_id
        )

    @classmethod
    def _read_json(cls, environ: Mapping[str, Any]) -> Mapping[str, Any]:
        try:
            length = int(str(environ.get("CONTENT_LENGTH", "0")))
        except ValueError as exc:
            raise ValueError("Content-Length must be an integer.") from exc
        if length < 1 or length > cls.MAX_BODY_BYTES:
            raise ValueError("Request body size is invalid.")
        raw = environ["wsgi.input"].read(length)
        if len(raw) != length:
            raise ValueError("Request body is incomplete.")
        try:
            source = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("Request body must be valid UTF-8.") from exc
        cls._validate_json_depth(source)
        try:
            payload = json.loads(
                source,
                object_pairs_hook=cls._unique_json_object,
                parse_float=Decimal,
                parse_constant=lambda token: (_ for _ in ()).throw(
                    ValueError(f"Invalid JSON constant: {token}.")
                ),
            )
        except (json.JSONDecodeError, ValueError) as exc:
            raise ValueError("Request body must be unambiguous JSON.") from exc
        if not isinstance(payload, Mapping):
            raise ValueError("Request body must be a JSON object.")
        return payload

    @classmethod
    def _validate_json_depth(cls, source: str) -> None:
        depth = 0
        in_string = False
        escaped = False
        for character in source:
            if in_string:
                if escaped:
                    escaped = False
                elif character == "\\":
                    escaped = True
                elif character == '"':
                    in_string = False
                continue
            if character == '"':
                in_string = True
            elif character in "[{":
                depth += 1
                if depth > cls.MAX_JSON_DEPTH:
                    raise ValueError("JSON nesting exceeds the supported limit.")
            elif character in "]}":
                depth -= 1
                if depth < 0:
                    raise ValueError("JSON nesting is malformed.")

    @staticmethod
    def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Request body contains duplicate JSON members.")
            result[key] = value
        return result

    @staticmethod
    def _schema_version(payload: Mapping[str, Any]) -> None:
        if type(payload.get("schema_version")) is not int or payload["schema_version"] != 1:
            raise ValueError("schema_version must equal integer 1.")

    @classmethod
    def _import_payload(cls, payload: Mapping[str, Any]):
        cls._schema_version(payload)
        if set(payload) != {"schema_version", "message_id", "thread_id", "sender", "subject", "body"}:
            raise ValueError("Inbound import body has unknown or missing fields.")
        message_id = cls._canonical_identifier(payload["message_id"], "message_id")
        thread_id = cls._canonical_identifier(payload["thread_id"], "thread_id")
        sender = cls._canonical_identifier(payload["sender"], "sender")
        subject = sanitize_header_text(payload["subject"], "subject", maximum=500)
        body = sanitize_text(payload["body"], "body", maximum=100_000)
        return message_id, thread_id, sender, subject, body

    @classmethod
    def _reply_payload(cls, payload: Mapping[str, Any]):
        cls._schema_version(payload)
        if set(payload) != {"schema_version", "reply_id", "parent_message_id", "subject", "body"}:
            raise ValueError("Reply draft body has unknown or missing fields.")
        reply_id = cls._canonical_identifier(payload["reply_id"], "reply_id")
        parent_id = cls._canonical_identifier(payload["parent_message_id"], "parent_message_id")
        subject = sanitize_header_text(payload["subject"], "subject", maximum=500)
        body = sanitize_text(payload["body"], "body", maximum=100_000)
        return reply_id, parent_id, subject, body

    @classmethod
    def _approval_payload(cls, payload: Mapping[str, Any]):
        cls._schema_version(payload)
        if set(payload) != {"schema_version", "reply_id", "state_version", "action_fingerprint"}:
            raise ValueError("Reply approval body has unknown or missing fields.")
        reply_id = cls._canonical_identifier(payload["reply_id"], "reply_id")
        version = payload["state_version"]
        if type(version) is not int or not 1 <= version <= (2**63 - 1):
            raise ValueError("state_version must be a positive SQLite integer.")
        fingerprint = payload["action_fingerprint"]
        if not isinstance(fingerprint, str) or re.fullmatch(r"[0-9a-f]{64}", fingerprint) is None:
            raise ValueError("action_fingerprint is malformed.")
        return reply_id, version, fingerprint

    @staticmethod
    def _canonical_identifier(value: Any, field: str) -> str:
        normalized = validate_identifier(value, field)
        if normalized != value:
            raise ValueError(f"{field} must be canonical.")
        return normalized

    @staticmethod
    def _require_json_content_type(environ: Mapping[str, Any]) -> None:
        media_type = str(environ.get("CONTENT_TYPE", "")).partition(";")[0]
        if media_type.strip().casefold() != "application/json":
            raise UnsupportedCandidateCommunicationMediaType(
                "Content-Type must be application/json."
            )

    @classmethod
    def _message_query(cls, environ: Mapping[str, Any]) -> tuple[int, str | None]:
        query = str(environ.get("QUERY_STRING", ""))
        if len(query) > 1_000 or re.search(r"%(?![0-9A-Fa-f]{2})", query):
            raise ValueError("Query string is malformed or too long.")
        pairs = parse_qsl(query, keep_blank_values=True, strict_parsing=True,
                          max_num_fields=2, errors="strict")
        values = dict(pairs)
        if len(values) != len(pairs) or set(values) - {"limit", "after"}:
            raise ValueError("Query has unknown or duplicate fields.")
        raw_limit = values.get("limit", "25")
        if not raw_limit.isascii() or not raw_limit.isdecimal() or len(raw_limit) > 3:
            raise ValueError("limit is malformed.")
        limit = int(raw_limit)
        if not 1 <= limit <= 100:
            raise ValueError("limit is outside the supported range.")
        after = values.get("after")
        if after is not None:
            after = cls._canonical_identifier(after, "after")
        return limit, after

    @classmethod
    def _single_query_value(cls, environ: Mapping[str, Any], name: str) -> str:
        query = str(environ.get("QUERY_STRING", ""))
        if len(query) > 1_000 or re.search(r"%(?![0-9A-Fa-f]{2})", query):
            raise ValueError("Query string is malformed or too long.")
        pairs = parse_qsl(query, keep_blank_values=True, strict_parsing=True,
                          max_num_fields=1, errors="strict")
        if len(pairs) != 1 or pairs[0][0] != name:
            raise ValueError(f"{name} is required and must be the only query parameter.")
        return cls._canonical_identifier(pairs[0][1], name)

    @staticmethod
    def _respond(start_response, status: str, payload: Mapping[str, Any], extra=None):
        body = json.dumps(dict(payload), sort_keys=True, separators=(",", ":")).encode("utf-8")
        headers = [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"),
        ]
        headers.extend(extra or [])
        start_response(status, headers)
        return (body,)


def candidate_communication_openapi_document() -> dict[str, Any]:
    """Return the strict OpenAPI contract for candidate inbox and reply previews."""
    error = {
        "type": "object",
        "required": ["error"],
        "properties": {"error": {"type": "string"}},
        "additionalProperties": False,
    }
    message_id = {
        "type": "string", "minLength": 1, "maxLength": 200,
        "pattern": "^[A-Za-z0-9][A-Za-z0-9._:@+-]*$",
    }
    import_schema = {
        "type": "object",
        "required": ["schema_version", "message_id", "thread_id", "sender", "subject", "body"],
        "properties": {
            "schema_version": {"type": "integer", "const": 1},
            "message_id": message_id,
            "thread_id": message_id,
            "sender": message_id,
            "subject": {"type": "string", "minLength": 1, "maxLength": 500},
            "body": {"type": "string", "minLength": 1, "maxLength": 100000},
        },
        "additionalProperties": False,
    }
    draft_schema = {
        "type": "object",
        "required": ["schema_version", "reply_id", "parent_message_id", "subject", "body"],
        "properties": {
            "schema_version": {"type": "integer", "const": 1},
            "reply_id": message_id,
            "parent_message_id": message_id,
            "subject": {"type": "string", "minLength": 1, "maxLength": 500},
            "body": {"type": "string", "minLength": 1, "maxLength": 100000},
        },
        "additionalProperties": False,
    }
    execution_schema = {
        "type": "object",
        "required": ["schema_version", "reply_id", "state_version", "action_fingerprint", "confirm_send"],
        "properties": {
            "schema_version": {"type": "integer", "const": 1},
            "reply_id": message_id,
            "state_version": {"type": "integer", "minimum": 1, "maximum": 9223372036854775807},
            "action_fingerprint": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "confirm_send": {"type": "boolean", "const": True},
        },
        "additionalProperties": False,
    }
    reconciliation_schema = {
        "type": "object",
        "required": ["schema_version", "reply_id", "state_version", "action_fingerprint", "delivered", "confirm_outcome"],
        "properties": {
            "schema_version": {"type": "integer", "const": 1},
            "reply_id": message_id,
            "state_version": {"type": "integer", "minimum": 1, "maximum": 9223372036854775807},
            "action_fingerprint": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "delivered": {"type": "boolean"},
            "confirm_outcome": {"type": "boolean", "const": True},
        },
        "additionalProperties": False,
    }
    approval_schema = {
        "type": "object",
        "required": ["schema_version", "reply_id", "state_version", "action_fingerprint"],
        "properties": {
            "schema_version": {"type": "integer", "const": 1},
            "reply_id": message_id,
            "state_version": {"type": "integer", "minimum": 1, "maximum": 9223372036854775807},
            "action_fingerprint": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
        },
        "additionalProperties": False,
    }
    response = {
        "type": "object",
        "required": ["schema_version", "reply_id", "parent_message_id", "thread_id",
                     "state_version", "status", "action_fingerprint", "parent", "reply"],
        "properties": {
            "schema_version": {"type": "integer", "const": 1},
            "reply_id": message_id,
            "parent_message_id": message_id,
            "thread_id": message_id,
            "state_version": {"type": "integer", "minimum": 1},
            "status": {"type": "string", "enum": ["draft", "approved", "sent"]},
            "action_fingerprint": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "parent": {"type": "object"},
            "reply": {"type": "object"},
        },
        "additionalProperties": False,
    }
    json_content = lambda schema: {"application/json": {"schema": schema}}
    return {
        "openapi": "3.1.0",
        "info": {"title": "CareerAgentAI candidate communication sandbox", "version": "1.0.0"},
        "paths": {
            "/v1/candidate/communications/messages": {
                "get": {
                    "operationId": "listCandidateMessages",
                    "security": [{"bearerAuth": []}],
                    "parameters": [
                        {"name": "limit", "in": "query", "schema": {"type": "integer", "minimum": 1, "maximum": 100}},
                        {"name": "after", "in": "query", "schema": message_id},
                    ],
                    "responses": {
                        "200": {"description": "Owner-scoped inbox page", "content": json_content({"type": "object"})},
                        "401": {"description": "Unauthorized", "content": json_content(error)},
                        "404": {"description": "Unknown owner", "content": json_content(error)},
                    },
                },
            },
            "/v1/candidate/communications/import": {
                "post": {
                    "operationId": "importSandboxInboundMessage",
                    "security": [{"bearerAuth": []}],
                    "requestBody": {"required": True, "content": json_content(import_schema)},
                    "responses": {
                        "201": {"description": "Synthetic inbound message imported without delivery", "content": json_content({"type": "object"})},
                        "400": {"description": "Invalid request", "content": json_content(error)},
                        "409": {"description": "Message identity conflict", "content": json_content(error)},
                    },
                },
            },
            "/v1/candidate/communications/reply-drafts": {
                "get": {
                    "operationId": "getCandidateReplyPreview",
                    "security": [{"bearerAuth": []}],
                    "parameters": [{"name": "reply_id", "in": "query", "required": True, "schema": message_id}],
                    "responses": {
                        "200": {"description": "Owner-scoped reply preview and current approval version", "content": json_content(response)},
                        "404": {"description": "Unknown reply", "content": json_content(error)},
                        "409": {"description": "Stale parent or draft snapshot", "content": json_content(error)},
                    },
                },
                "post": {
                    "operationId": "createCandidateReplyDraft",
                    "security": [{"bearerAuth": []}],
                    "requestBody": {"required": True, "content": json_content(draft_schema)},
                    "responses": {
                        "201": {"description": "Sandbox reply draft preview", "content": json_content(response)},
                        "400": {"description": "Invalid request", "content": json_content(error)},
                        "404": {"description": "Unknown parent", "content": json_content(error)},
                        "409": {"description": "Reply identity conflict", "content": json_content(error)},
                    },
                },
            },
            "/v1/candidate/communications/reply-drafts/execution": {
                "get": {
                    "operationId": "getCandidateReplyExecution",
                    "security": [{"bearerAuth": []}],
                    "parameters": [
                        {"name": "reply_id", "in": "query", "required": True, "schema": message_id},
                        {"name": "action_fingerprint", "in": "query", "required": True,
                         "schema": {"type": "string", "pattern": "^[0-9a-f]{64}$"}},
                    ],
                    "responses": {
                        "200": {"description": "Read-only durable reply execution state", "content": json_content({"type": "object"})},
                        "404": {"description": "Unknown execution", "content": json_content(error)},
                        "409": {"description": "Stale reply identity", "content": json_content(error)},
                    },
                },
            },
            "/v1/candidate/communications/reply-drafts/execute": {
                "post": {
                    "operationId": "executeApprovedCandidateReply",
                    "security": [{"bearerAuth": []}],
                    "requestBody": {"required": True, "content": json_content(execution_schema)},
                    "responses": {
                        "200": {"description": "Reply delivered once or idempotent durable result", "content": json_content({"type": "object"})},
                        "202": {"description": "Reply execution is active or requires reconciliation", "content": json_content({"type": "object"})},
                        "400": {"description": "Invalid request", "content": json_content(error)},
                        "404": {"description": "Unknown reply", "content": json_content(error)},
                        "409": {"description": "Fresh approval required or reply conflict", "content": json_content(error)},
                    },
                },
            },
            "/v1/candidate/communications/reply-drafts/reconcile": {
                "post": {
                    "operationId": "reconcileCandidateReplyExecution",
                    "security": [{"bearerAuth": []}],
                    "requestBody": {"required": True, "content": json_content(reconciliation_schema)},
                    "responses": {
                        "200": {"description": "Provider evidence reconciled; a no-effect result requires fresh approval", "content": json_content({"type": "object"})},
                        "400": {"description": "Invalid request", "content": json_content(error)},
                        "404": {"description": "Unknown reply", "content": json_content(error)},
                        "409": {"description": "Provider evidence or state version conflict", "content": json_content(error)},
                    },
                },
            },
            "/v1/candidate/communications/reply-drafts/approve": {
                "post": {
                    "operationId": "approveCandidateReplyPreview",
                    "security": [{"bearerAuth": []}],
                    "requestBody": {"required": True, "content": json_content(approval_schema)},
                    "responses": {
                        "200": {"description": "Version-bound approval receipt; no delivery occurs", "content": json_content(response)},
                        "400": {"description": "Invalid request", "content": json_content(error)},
                        "404": {"description": "Unknown reply", "content": json_content(error)},
                        "409": {"description": "Stale approval version or fingerprint", "content": json_content(error)},
                    },
                },
            },
        },
        "components": {"securitySchemes": {"bearerAuth": {"type": "http", "scheme": "bearer"}}},
    }
