from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone

import pytest

from career_agent_ai.application.communication import (
    CommunicationMessage,
    CommunicationService,
    FakeCommunicationAdapter,
    MessageDirection,
)
from career_agent_ai.application.external_actions import ExternalActionService
from career_agent_ai.application.external_actions import ExternalActionStatus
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


def parent_message() -> CommunicationMessage:
    return CommunicationMessage(
        message_id="inbound-1",
        thread_id="thread-1",
        sender="recruiter@example.test",
        recipient="candidate@example.test",
        subject="Interview invitation",
        body="Would you be available next week?",
        direction=MessageDirection.INBOUND,
        created_at=datetime(2026, 11, 1, tzinfo=timezone.utc),
    )


def reply_message(parent: CommunicationMessage) -> CommunicationMessage:
    return CommunicationMessage(
        message_id="reply-1",
        thread_id=parent.thread_id,
        sender=parent.recipient,
        recipient=parent.sender,
        subject=parent.subject,
        body="Thank you. Tuesday works for me.",
        direction=MessageDirection.DRAFT,
        created_at=datetime(2026, 11, 2, tzinfo=timezone.utc),
        in_reply_to=parent.message_id,
    )


def communication_stack(database: SQLiteDatabase):
    repository = SQLiteCommunicationRepository(database)
    provider = FakeCommunicationAdapter()
    operations = SQLiteExternalActionOperationRepository(database)
    external = ExternalActionService(
        operations,
        CommunicationService.action_adapter(provider, repository),
    )
    return CommunicationService(repository, provider, external), repository, operations, provider


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("sender", "attacker@example.test"),
        ("recipient", "attacker@example.test"),
    ],
)
def test_service_rejects_reply_addresses_not_bound_to_parent_before_persistence(
    field, value
):
    database = SQLiteDatabase()
    service, repository, operations, provider = communication_stack(database)
    parent = parent_message()
    repository.save(parent)
    valid_reply = reply_message(parent)
    invalid_reply = replace(valid_reply, **{field: value})

    with pytest.raises(ValueError, match="addresses"):
        service.reply(
            "reply:1", parent.message_id, invalid_reply, human_approved=True
        )

    assert repository.get(valid_reply.message_id) is None
    assert operations.get("reply:1") is None
    assert provider.calls == []
    database.close()


def test_reply_retry_rechecks_parent_address_binding_before_provider_execution():
    database = SQLiteDatabase()
    service, repository, operations, provider = communication_stack(database)
    parent = parent_message()
    repository.save(parent)
    valid_reply = reply_message(parent)

    with pytest.raises(PermissionError, match="human approval"):
        service.reply(
            "reply:retry", parent.message_id, valid_reply, human_approved=False
        )
    assert operations.get("reply:retry").status == ExternalActionStatus.PREPARED

    rebound = replace(valid_reply, recipient="attacker@example.test")
    with pytest.raises(ValueError, match="addresses"):
        service.reply(
            "reply:retry", parent.message_id, rebound, human_approved=True
        )

    assert operations.get("reply:retry").status == ExternalActionStatus.PREPARED
    assert repository.get(valid_reply.message_id).direction == MessageDirection.DRAFT
    assert provider.calls == []
    database.close()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("sender", "attacker@example.test"),
        ("recipient", "attacker@example.test"),
    ],
)
def test_fake_provider_rejects_reply_address_rebinding_before_delivery(field, value):
    provider = FakeCommunicationAdapter()
    parent = parent_message()
    invalid_reply = replace(reply_message(parent), **{field: value})

    with pytest.raises(ValueError, match="addresses"):
        provider.reply("reply:direct", parent, invalid_reply)

    assert provider.calls == []


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("sender", "attacker@example.test"),
        ("recipient", "attacker@example.test"),
    ],
)
def test_sqlite_sandbox_provider_rejects_reply_address_rebinding_without_ledger_effect(
    field, value
):
    database = SQLiteDatabase()
    provider = SQLiteSandboxCommunicationProvider(database)
    parent = parent_message()
    provider._save_message(parent)
    invalid_reply = replace(reply_message(parent), **{field: value})

    with pytest.raises(ValueError, match="addresses"):
        provider.reply("reply:sandbox", parent, invalid_reply)

    connection = database.connection
    for table in (
        "sandbox_communication_intents",
        "sandbox_communication_attempts",
        "sandbox_communication_deliveries",
    ):
        assert connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
    assert provider.calls == []
    database.close()


def test_sqlite_sandbox_provider_delivers_correctly_addressed_reply_once_with_evidence():
    database = SQLiteDatabase()
    provider = SQLiteSandboxCommunicationProvider(database)
    parent = parent_message()
    provider._save_message(parent)
    reply = reply_message(parent)

    delivered = provider.reply("reply:sandbox", parent, reply)
    evidence = provider.verify_delivery("reply:sandbox")

    assert delivered == replace(reply, direction=MessageDirection.OUTBOUND)
    assert delivered.sender == parent.recipient
    assert delivered.recipient == parent.sender
    assert provider.delivery_count("reply:sandbox") == 1
    assert evidence.message == delivered
    assert evidence.state.value == "present"
    assert database.connection.execute(
        "SELECT replays FROM sandbox_communication_deliveries WHERE operation_id = ?",
        ("reply:sandbox",),
    ).fetchone()[0] == 0
    database.close()



def test_parent_address_change_after_service_validation_fails_before_provider_and_releases_claim():
    database = SQLiteDatabase()

    class MutatingParentRepository(SQLiteCommunicationRepository):
        def __init__(self, value):
            super().__init__(value)
            self.parent_reads = 0

        def get(self, message_id):
            if message_id == "inbound-1":
                self.parent_reads += 1
                if self.parent_reads == 3:
                    self._database.connection.execute(
                        "UPDATE communication_messages SET recipient = ? WHERE message_id = ?",
                        ("attacker@example.test", message_id),
                    )
                    self._database.connection.commit()
            return super().get(message_id)

    repository = MutatingParentRepository(database)
    provider = FakeCommunicationAdapter()
    operations = SQLiteExternalActionOperationRepository(database)
    external = ExternalActionService(
        operations,
        CommunicationService.action_adapter(provider, repository),
    )
    service = CommunicationService(repository, provider, external)
    parent = parent_message()
    repository.save(parent)

    assert service.reply(
        "reply:parent-race", parent.message_id, reply_message(parent), human_approved=True
    ) is None

    assert operations.get("reply:parent-race").status == ExternalActionStatus.FAILED
    assert repository.get("reply-1").direction == MessageDirection.DRAFT
    assert database.connection.execute(
        "SELECT delivery_operation_id FROM communication_messages WHERE message_id = ?",
        ("reply-1",),
    ).fetchone()[0] is None
    assert provider.calls == []
    database.close()
