from __future__ import annotations

from datetime import datetime, timezone

import pytest

from career_agent_ai.application.communication import (
    CommunicationMessage,
    CommunicationReconciliationEvidenceError,
    CommunicationService,
    DeliveryEvidenceState,
    MessageDirection,
)
from career_agent_ai.application.external_actions import (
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
    SandboxCommunicationOutcome,
    SQLiteSandboxCommunicationProvider,
)


def _reply_pair() -> tuple[CommunicationMessage, CommunicationMessage]:
    created_at = datetime(2026, 11, 29, 9, 0, tzinfo=timezone.utc)
    parent = CommunicationMessage(
        message_id="inbound-reply-parent",
        thread_id="recruiter-thread",
        sender="recruiter@example.test",
        recipient="candidate@example.test",
        subject="Interview availability",
        body="Could you share your availability for next week?",
        direction=MessageDirection.INBOUND,
        created_at=created_at,
    )
    reply = CommunicationMessage(
        message_id="candidate-reply-draft",
        thread_id=parent.thread_id,
        sender="candidate@example.test",
        recipient="recruiter@example.test",
        subject="Re: Interview availability",
        body="Thank you. I am available Tuesday or Thursday afternoon.",
        direction=MessageDirection.DRAFT,
        created_at=created_at,
        in_reply_to=parent.message_id,
    )
    return parent, reply


def _stack(database: SQLiteDatabase, plan):
    provider = SQLiteSandboxCommunicationProvider(database, plan)
    messages = SQLiteCommunicationRepository(database)
    operations = SQLiteExternalActionOperationRepository(database)
    external = ExternalActionService(
        operations,
        CommunicationService.action_adapter(provider, messages),
    )
    service = CommunicationService(
        messages,
        provider,
        external,
        require_provider_evidence=True,
    )
    return service, provider, operations


def test_reply_no_effect_retry_requires_absence_evidence_and_fresh_approval_after_restart(
    tmp_path,
):
    path = str(tmp_path / "candidate-reply-recovery.sqlite")
    operation_id = "reply:candidate-recovery"
    parent, reply = _reply_pair()
    first_database = SQLiteDatabase(path)
    SQLiteCommunicationRepository(first_database).save(parent)
    planned_attempts = []

    def first_plan(key, attempt):
        planned_attempts.append((key, attempt))
        return SandboxCommunicationOutcome.NO_EFFECT

    service, provider, operations = _stack(first_database, first_plan)

    with pytest.raises(PermissionError, match="Explicit human approval"):
        service.reply(
            operation_id,
            parent.message_id,
            reply,
            human_approved=False,
        )
    assert planned_attempts == []
    assert provider.delivery_count(operation_id) == 0
    assert operations.get(operation_id).status == ExternalActionStatus.PREPARED

    assert service.reply(
        operation_id,
        parent.message_id,
        reply,
        human_approved=True,
    ) is None
    assert operations.get(operation_id).status == ExternalActionStatus.FAILED
    assert provider.verify_delivery(operation_id).state == DeliveryEvidenceState.ABSENT_CONFIRMED
    assert planned_attempts == [(operation_id, 1)]
    first_database.close()

    restarted_database = SQLiteDatabase(path)
    restarted_plan_calls = []

    def restarted_plan(key, attempt):
        restarted_plan_calls.append((key, attempt))
        return SandboxCommunicationOutcome.SUCCESS

    service, provider, operations = _stack(restarted_database, restarted_plan)
    reopened = service.reopen_failed_reply(
        operation_id,
        parent.message_id,
        reply.message_id,
    )
    assert reopened.status == ExternalActionStatus.PREPARED

    with pytest.raises(PermissionError, match="Explicit human approval"):
        service.reply(
            operation_id,
            parent.message_id,
            reply,
            human_approved=False,
        )
    assert restarted_plan_calls == []
    assert provider.delivery_count(operation_id) == 0

    delivered = service.reply(
        operation_id,
        parent.message_id,
        reply,
        human_approved=True,
    )
    assert delivered is not None
    assert delivered.direction == MessageDirection.OUTBOUND
    assert delivered.message_id == reply.message_id
    assert delivered.thread_id == parent.thread_id
    assert delivered.in_reply_to == parent.message_id
    assert operations.get(operation_id).status == ExternalActionStatus.SUCCEEDED
    assert restarted_plan_calls == [(operation_id, 2)]

    attempts = restarted_database.connection.execute(
        """SELECT attempt_no, outcome FROM sandbox_communication_attempts
           WHERE operation_id = ? ORDER BY attempt_no""",
        (operation_id,),
    ).fetchall()
    assert attempts == [(1, "no_effect"), (2, "success")]
    assert provider.delivery_count(operation_id) == 1
    assert restarted_database.connection.execute(
        """SELECT replays FROM sandbox_communication_deliveries
           WHERE operation_id = ?""",
        (operation_id,),
    ).fetchone() == (0,)
    evidence = provider.verify_delivery(operation_id)
    assert evidence.state == DeliveryEvidenceState.PRESENT
    assert evidence.message == delivered
    assert restarted_database.connection.execute(
        """SELECT parent_fingerprint FROM sandbox_communication_reply_parents
           WHERE operation_id = ?""",
        (operation_id,),
    ).fetchone()[0]
    restarted_database.close()


def test_failed_reply_cannot_reopen_when_provider_evidence_is_present(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "reply-conflicting-evidence.sqlite"))
    operation_id = "reply:conflicting-evidence"
    parent, reply = _reply_pair()
    SQLiteCommunicationRepository(database).save(parent)
    planned_attempts = []
    service, provider, operations = _stack(
        database,
        lambda key, attempt: planned_attempts.append((key, attempt))
        or SandboxCommunicationOutcome.NO_EFFECT,
    )

    assert service.reply(
        operation_id,
        parent.message_id,
        reply,
        human_approved=True,
    ) is None
    assert operations.get(operation_id).status == ExternalActionStatus.FAILED
    assert planned_attempts == [(operation_id, 1)]

    delivered = CommunicationMessage(
        **{**reply.__dict__, "direction": MessageDirection.OUTBOUND}
    )
    provider._save_message(delivered)
    fingerprint = provider._fingerprint("reply", reply)
    database.connection.execute(
        """INSERT INTO sandbox_communication_deliveries
           (operation_id, fingerprint, message_id, action, replays)
           VALUES (?, ?, ?, 'reply', 0)""",
        (operation_id, fingerprint, delivered.message_id),
    )
    database.connection.commit()

    with pytest.raises(
        CommunicationReconciliationEvidenceError,
        match="has not confirmed that no delivery occurred",
    ):
        service.reopen_failed_reply(
            operation_id,
            parent.message_id,
            reply.message_id,
        )

    assert operations.get(operation_id).status == ExternalActionStatus.FAILED
    assert planned_attempts == [(operation_id, 1)]
    assert provider.delivery_count(operation_id) == 1
    assert database.connection.execute(
        """SELECT COUNT(*) FROM sandbox_communication_attempts
           WHERE operation_id = ?""",
        (operation_id,),
    ).fetchone() == (1,)
    database.close()
