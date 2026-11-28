from __future__ import annotations

from datetime import datetime, timezone
from threading import Event, Thread

import pytest

from career_agent_ai.application.communication import (
    CommunicationMessage,
    CommunicationReconciliationEvidenceError,
    CommunicationService,
    DeliveryEvidenceState,
    MessageDirection,
    PreDeliveryCommunicationError,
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


def _message() -> CommunicationMessage:
    return CommunicationMessage(
        message_id="message-evidence",
        thread_id="thread-evidence",
        sender="candidate@example.test",
        recipient="recruiter@example.test",
        subject="Sandbox opportunity",
        body="This stays inside the sandbox.",
        direction=MessageDirection.DRAFT,
        created_at=datetime(2026, 11, 19, tzinfo=timezone.utc),
    )


def _stack(database: SQLiteDatabase, plan):
    provider = SQLiteSandboxCommunicationProvider(database, plan)
    messages = SQLiteCommunicationRepository(database)
    operations = SQLiteExternalActionOperationRepository(database)
    external = ExternalActionService(
        operations, CommunicationService.action_adapter(provider, messages)
    )
    service = CommunicationService(
        messages, provider, external, require_provider_evidence=True
    )
    return service, provider, operations


def test_timeout_after_effect_requires_present_provider_evidence(tmp_path):
    path = str(tmp_path / "messages.db")
    database = SQLiteDatabase(path)
    service, provider, operations = _stack(
        database,
        lambda _key, _attempt: SandboxCommunicationOutcome.TIMEOUT_AFTER_EFFECT,
    )
    service.create_draft(_message())

    assert service.send(
        "send:evidence", "message-evidence", human_approved=True
    ) is None
    assert operations.get("send:evidence").status == ExternalActionStatus.RECONCILIATION_REQUIRED
    assert provider.delivery_count("send:evidence") == 1
    database.close()

    restarted = SQLiteDatabase(path)
    service, provider, operations = _stack(restarted, None)
    evidence = provider.verify_delivery("send:evidence")
    assert evidence.state == DeliveryEvidenceState.PRESENT

    with pytest.raises(
        CommunicationReconciliationEvidenceError,
        match="no delivery",
    ):
        service.resolve_reconciliation("send:evidence", delivered=False)
    assert operations.get("send:evidence").status == ExternalActionStatus.RECONCILIATION_REQUIRED

    resolved = service.resolve_reconciliation("send:evidence", delivered=True)
    assert resolved.status == ExternalActionStatus.SUCCEEDED
    assert provider.delivery_count("send:evidence") == 1


def test_interrupted_before_effect_rejects_false_positive_then_retries(tmp_path):
    path = str(tmp_path / "messages.db")
    database = SQLiteDatabase(path)
    service, provider, operations = _stack(
        database,
        lambda _key, attempt: (
            SandboxCommunicationOutcome.INTERRUPTED_BEFORE_EFFECT
            if attempt == 1
            else SandboxCommunicationOutcome.SUCCESS
        ),
    )
    service.create_draft(_message())
    assert service.send(
        "send:evidence", "message-evidence", human_approved=True
    ) is None
    assert provider.verify_delivery("send:evidence").state == DeliveryEvidenceState.ABSENT_CONFIRMED

    with pytest.raises(CommunicationReconciliationEvidenceError, match="does not match"):
        service.resolve_reconciliation("send:evidence", delivered=True)
    reopened = service.resolve_reconciliation("send:evidence", delivered=False)
    assert reopened.status == ExternalActionStatus.PREPARED

    delivered = service.send(
        "send:evidence", "message-evidence", human_approved=True
    )
    assert delivered is not None and delivered.direction == MessageDirection.OUTBOUND
    assert provider.delivery_count("send:evidence") == 1


def test_durable_provider_replays_one_effect_and_rejects_changed_intent(tmp_path):
    path = str(tmp_path / "messages.db")
    database = SQLiteDatabase(path)
    provider = SQLiteSandboxCommunicationProvider(database)
    original = _message()
    assert provider.draft(original) == original
    delivered = provider.send("send:evidence", original)
    assert provider.read(original.message_id) == delivered
    database.close()

    restarted = SQLiteDatabase(path)
    provider = SQLiteSandboxCommunicationProvider(restarted)
    assert provider.send("send:evidence", original) == delivered
    assert provider.delivery_count("send:evidence") == 1
    changed = CommunicationMessage(
        **{**original.__dict__, "body": "Changed body"}
    )
    with pytest.raises(PreDeliveryCommunicationError, match="different message intent"):
        provider.send("send:evidence", changed)
    assert provider.delivery_count("send:evidence") == 1


def test_provider_confirms_no_effect_and_rejects_nested_evidence_lookup(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "messages.db"))
    provider = SQLiteSandboxCommunicationProvider(
        database,
        lambda _key, _attempt: SandboxCommunicationOutcome.NO_EFFECT,
    )
    provider.draft(_message())
    with pytest.raises(PreDeliveryCommunicationError, match="no delivery"):
        provider.send("send:evidence", _message())
    assert provider.verify_delivery("send:evidence").state == DeliveryEvidenceState.ABSENT_CONFIRMED

    database.connection.execute("BEGIN")
    with pytest.raises(PreDeliveryCommunicationError, match="inside a transaction"):
        provider.verify_delivery("send:evidence")
    database.connection.rollback()


def test_service_requires_a_verifiable_provider():
    from career_agent_ai.application.communication import FakeCommunicationAdapter

    database = SQLiteDatabase()
    provider = FakeCommunicationAdapter()
    messages = SQLiteCommunicationRepository(database)
    external = ExternalActionService(
        SQLiteExternalActionOperationRepository(database),
        CommunicationService.action_adapter(provider, messages),
    )
    with pytest.raises(TypeError, match="does not support"):
        CommunicationService(
            messages, provider, external, require_provider_evidence=True
        )


@pytest.mark.parametrize(
    "outcome",
    [
        SandboxCommunicationOutcome.TIMEOUT_AFTER_EFFECT,
        SandboxCommunicationOutcome.INTERRUPTED_BEFORE_EFFECT,
    ],
)
def test_delivery_evidence_lookup_during_inflight_writer_fails_closed(tmp_path, outcome):
    path = str(tmp_path / "messages.db")
    reader_database = SQLiteDatabase(path)
    reader_service, reader_provider, reader_operations = _stack(reader_database, None)
    message = _message()
    reader_service.create_draft(message)
    reader_database.connection.execute("PRAGMA busy_timeout = 0")
    entered = Event()
    release = Event()
    worker_results = []
    operation_id = "send:writer-contention"

    def plan(_key, _attempt):
        entered.set()
        if not release.wait(timeout=15):
            raise AssertionError("writer outcome plan was not released")
        return outcome

    def send():
        writer_database = SQLiteDatabase(path)
        try:
            service, _provider, _operations = _stack(writer_database, plan)
            worker_results.append(
                service.send(operation_id, message.message_id, human_approved=True)
            )
        except BaseException as exc:
            worker_results.append(exc)
        finally:
            writer_database.close()

    thread = Thread(target=send)
    thread.start()
    try:
        assert entered.wait(timeout=10)
        with pytest.raises(PreDeliveryCommunicationError, match="busy"):
            reader_provider.verify_delivery(operation_id)
    finally:
        release.set()
    thread.join(timeout=30)
    assert not thread.is_alive()
    assert worker_results == [None]
    assert reader_operations.get(operation_id).status == ExternalActionStatus.RECONCILIATION_REQUIRED

    evidence = reader_provider.verify_delivery(operation_id)
    if outcome == SandboxCommunicationOutcome.TIMEOUT_AFTER_EFFECT:
        assert evidence.state == DeliveryEvidenceState.PRESENT
        reader_service.resolve_reconciliation(operation_id, delivered=True)
        expected_attempts = [outcome.value]
    else:
        assert evidence.state == DeliveryEvidenceState.ABSENT_CONFIRMED
        reader_service.resolve_reconciliation(operation_id, delivered=False)
        delivered = reader_service.send(
            operation_id, message.message_id, human_approved=True
        )
        assert delivered is not None and delivered.direction == MessageDirection.OUTBOUND
        expected_attempts = [outcome.value, SandboxCommunicationOutcome.SUCCESS.value]

    assert reader_operations.get(operation_id).status == ExternalActionStatus.SUCCEEDED
    assert reader_provider.read(message.message_id).direction == MessageDirection.OUTBOUND
    attempts = reader_database.connection.execute(
        "SELECT outcome FROM sandbox_communication_attempts "
        "WHERE operation_id = ? ORDER BY attempt_no",
        (operation_id,),
    ).fetchall()
    assert [row[0] for row in attempts] == expected_attempts
    replays = reader_database.connection.execute(
        "SELECT replays FROM sandbox_communication_deliveries WHERE operation_id = ?",
        (operation_id,),
    ).fetchone()
    assert replays == (0,)
    reader_database.close()
