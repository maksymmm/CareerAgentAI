from __future__ import annotations

from datetime import datetime, timezone

import pytest

from career_agent_ai.application.communication import (
    CommunicationMessage,
    CommunicationService,
    MessageDirection,
)
from career_agent_ai.application.communication.communication_adapter import (
    CommunicationReconciliationEvidenceError,
    DeliveryEvidenceState,
)
from career_agent_ai.application.external_actions import (
    ExternalActionOperation,
    ExternalActionService,
    ExternalActionStatus,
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
    SandboxCommunicationOutcome,
)


OPERATION_ID = "candidate-reply:reply-1"


def _parent() -> CommunicationMessage:
    return CommunicationMessage(
        message_id="inbound-1",
        thread_id="thread-1",
        sender="recruiter@example.test",
        recipient="candidate@example.test",
        subject="Interview invitation",
        body="Would Tuesday work?",
        direction=MessageDirection.INBOUND,
        created_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
    )


def _reply() -> CommunicationMessage:
    return CommunicationMessage(
        message_id="reply-1",
        thread_id="thread-1",
        sender="candidate@example.test",
        recipient="recruiter@example.test",
        subject="Re: Interview invitation",
        body="Tuesday works for me.",
        direction=MessageDirection.DRAFT,
        created_at=datetime(2026, 1, 2, 0, 1, tzinfo=timezone.utc),
        in_reply_to="inbound-1",
    )


def _stack(path, plan=None):
    database = SQLiteDatabase(str(path))
    messages = SQLiteCommunicationRepository(database)
    operations = SQLiteExternalActionOperationRepository(database)
    provider = SQLiteSandboxCommunicationProvider(database, plan)
    external_actions = ExternalActionService(
        operations,
        CommunicationService.action_adapter(provider, messages),
    )
    service = CommunicationService(
        messages,
        provider,
        external_actions,
        require_provider_evidence=True,
    )
    return service, database, messages, operations, provider


def _attempts(database: SQLiteDatabase):
    rows = database.connection.execute(
        "SELECT attempt_no, outcome FROM sandbox_communication_attempts "
        "WHERE operation_id = ? ORDER BY attempt_no",
        (OPERATION_ID,),
    ).fetchall()
    return [tuple(row) for row in rows]


def _delivery_replays(database: SQLiteDatabase) -> int:
    row = database.connection.execute(
        "SELECT replays FROM sandbox_communication_deliveries WHERE operation_id = ?",
        (OPERATION_ID,),
    ).fetchone()
    return 0 if row is None else int(row[0])


def test_reply_timeout_after_effect_reconciles_after_restart_without_replay(tmp_path):
    path = tmp_path / "reply-timeout.sqlite"
    first, first_db, first_messages, first_operations, first_provider = _stack(
        path,
        lambda _key, _attempt: SandboxCommunicationOutcome.TIMEOUT_AFTER_EFFECT,
    )
    parent = _parent()
    reply = _reply()
    first_messages.save(parent)

    assert first.reply(
        OPERATION_ID, parent.message_id, reply, human_approved=True
    ) is None
    assert first_operations.get(OPERATION_ID).status == (
        ExternalActionStatus.RECONCILIATION_REQUIRED
    )
    assert first_messages.get(reply.message_id).direction == MessageDirection.DRAFT
    assert first_provider.delivery_count(OPERATION_ID) == 1
    assert first_provider.verify_delivery(OPERATION_ID).state == DeliveryEvidenceState.PRESENT
    first_db.close()

    restarted, restarted_db, restarted_messages, restarted_operations, restarted_provider = (
        _stack(
            path,
            lambda _key, _attempt: SandboxCommunicationOutcome.NO_EFFECT,
        )
    )
    resolved = restarted.resolve_reconciliation(OPERATION_ID, delivered=True)
    assert resolved.status == ExternalActionStatus.SUCCEEDED
    delivered = restarted_messages.get(reply.message_id)
    assert delivered is not None and delivered.direction == MessageDirection.OUTBOUND

    repeated = restarted.reply(
        OPERATION_ID, parent.message_id, reply, human_approved=True
    )
    assert repeated == delivered
    assert restarted_provider.calls == []
    assert restarted_provider.delivery_count(OPERATION_ID) == 1
    assert _attempts(restarted_db) == [(1, "timeout_after_effect")]
    assert _delivery_replays(restarted_db) == 0
    restarted_db.close()


def test_reply_no_effect_requires_reopen_and_fresh_approval_after_restart(tmp_path):
    path = tmp_path / "reply-no-effect.sqlite"

    def first_plan(_key, attempt):
        return (
            SandboxCommunicationOutcome.NO_EFFECT
            if attempt == 1
            else SandboxCommunicationOutcome.SUCCESS
        )

    first, first_db, first_messages, first_operations, first_provider = _stack(
        path, first_plan
    )
    parent = _parent()
    reply = _reply()
    first_messages.save(parent)

    assert first.reply(
        OPERATION_ID, parent.message_id, reply, human_approved=True
    ) is None
    assert first_operations.get(OPERATION_ID).status == ExternalActionStatus.FAILED
    assert first_provider.verify_delivery(OPERATION_ID).state == (
        DeliveryEvidenceState.ABSENT_CONFIRMED
    )
    first_db.close()

    restarted, restarted_db, restarted_messages, restarted_operations, restarted_provider = (
        _stack(path, lambda _key, _attempt: SandboxCommunicationOutcome.SUCCESS)
    )
    with pytest.raises(ValueError, match="not a communication send"):
        restarted.reopen_failed_send(OPERATION_ID, reply.message_id)
    assert restarted_operations.get(OPERATION_ID).status == ExternalActionStatus.FAILED

    reopened = restarted.reopen_failed(OPERATION_ID, reply.message_id)
    assert reopened.status == ExternalActionStatus.PREPARED

    with pytest.raises(PermissionError, match="human approval"):
        restarted.reply(
            OPERATION_ID, parent.message_id, reply, human_approved=False
        )
    assert restarted_provider.calls == []
    assert restarted_operations.get(OPERATION_ID).status == ExternalActionStatus.PREPARED

    delivered = restarted.reply(
        OPERATION_ID, parent.message_id, reply, human_approved=True
    )
    assert delivered is not None and delivered.direction == MessageDirection.OUTBOUND
    assert restarted_operations.get(OPERATION_ID).status == ExternalActionStatus.SUCCEEDED
    assert restarted_messages.get(reply.message_id) == delivered
    assert restarted_provider.delivery_count(OPERATION_ID) == 1
    assert _attempts(restarted_db) == [
        (1, "no_effect"),
        (2, "success"),
    ]
    assert _delivery_replays(restarted_db) == 0
    assert restarted_provider.calls == [("reply", OPERATION_ID)]
    restarted_db.close()


def test_failed_reply_cannot_reopen_when_provider_evidence_shows_delivery(tmp_path):
    path = tmp_path / "reply-present-evidence.sqlite"
    service, database, messages, operations, provider = _stack(path)
    parent = _parent()
    reply = _reply()
    messages.save(parent)
    messages.save(reply)

    provider.reply(OPERATION_ID, parent, reply)
    operations.create(
        ExternalActionOperation(
            OPERATION_ID,
            "communication.reply",
            {
                "message_id": reply.message_id,
                "parent_message_id": parent.message_id,
            },
        )
    )
    operations.transition(
        OPERATION_ID,
        ExternalActionStatus.PREPARED,
        ExternalActionStatus.IN_PROGRESS,
    )
    operations.transition(
        OPERATION_ID,
        ExternalActionStatus.IN_PROGRESS,
        ExternalActionStatus.FAILED,
        error="synthetic terminal-write fault",
    )

    with pytest.raises(
        CommunicationReconciliationEvidenceError,
        match="not confirmed that no delivery occurred",
    ):
        service.reopen_failed(OPERATION_ID, reply.message_id)

    assert operations.get(OPERATION_ID).status == ExternalActionStatus.FAILED
    assert provider.delivery_count(OPERATION_ID) == 1
    database.close()


def test_failed_reply_reopen_rejects_rebound_parent_or_address(tmp_path):
    path = tmp_path / "reply-rebound-parent.sqlite"
    service, database, messages, operations, _provider = _stack(path)
    parent = _parent()
    messages.save(parent)
    reply = _reply()
    rebound = CommunicationMessage(
        message_id=reply.message_id,
        thread_id=reply.thread_id,
        sender="attacker@example.test",
        recipient=reply.recipient,
        subject=reply.subject,
        body=reply.body,
        direction=MessageDirection.DRAFT,
        created_at=reply.created_at,
        in_reply_to=reply.in_reply_to,
    )
    messages.save(rebound)
    operations.create(
        ExternalActionOperation(
            OPERATION_ID,
            "communication.reply",
            {
                "message_id": rebound.message_id,
                "parent_message_id": parent.message_id,
            },
        )
    )
    operations.transition(
        OPERATION_ID,
        ExternalActionStatus.PREPARED,
        ExternalActionStatus.IN_PROGRESS,
    )
    operations.transition(
        OPERATION_ID,
        ExternalActionStatus.IN_PROGRESS,
        ExternalActionStatus.FAILED,
        error="synthetic no-effect",
    )

    with pytest.raises(ValueError, match="persisted parent"):
        service.reopen_failed(OPERATION_ID, rebound.message_id)
    assert operations.get(OPERATION_ID).status == ExternalActionStatus.FAILED
    database.close()
