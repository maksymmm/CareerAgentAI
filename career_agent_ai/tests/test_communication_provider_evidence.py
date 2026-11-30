from __future__ import annotations

from datetime import datetime, timezone

import multiprocessing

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
from career_agent_ai_test_support.communication_evidence import (
    send_with_uncommitted_delivery_process,
    verify_delivery_process,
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



def test_cross_process_delivery_evidence_fails_closed_until_commit(tmp_path):
    path = str(tmp_path / "communication-cross-process.db")
    initialized = SQLiteDatabase(path)
    SQLiteSandboxCommunicationProvider(initialized)
    initialized.close()

    context = multiprocessing.get_context("spawn")
    unknown_ready = context.Event()
    unknown_start = context.Event()
    unknown_begin = context.Event()
    present_ready = context.Event()
    present_start = context.Event()
    present_begin = context.Event()
    writer_ready = context.Event()
    writer_start = context.Event()
    delivery_inserted = context.Event()
    release_writer = context.Event()
    unknown_receiver, unknown_sender = context.Pipe(duplex=False)
    present_receiver, present_sender = context.Pipe(duplex=False)
    writer_receiver, writer_sender = context.Pipe(duplex=False)
    operation_id = "send:cross-process-delivery"

    unknown_verifier = context.Process(
        target=verify_delivery_process,
        args=(
            path, unknown_ready, unknown_start, unknown_begin,
            unknown_sender, operation_id, 0,
        ),
    )
    present_verifier = context.Process(
        target=verify_delivery_process,
        args=(
            path, present_ready, present_start, present_begin,
            present_sender, operation_id, 15000,
        ),
    )
    writer = context.Process(
        target=send_with_uncommitted_delivery_process,
        args=(
            path, writer_ready, writer_start, delivery_inserted,
            release_writer, writer_sender, operation_id,
        ),
    )
    processes = (unknown_verifier, present_verifier, writer)
    unknown_result = None
    present_result = None
    writer_result = None

    try:
        unknown_verifier.start()
        unknown_sender.close()
        assert unknown_ready.wait(timeout=20), "unknown verifier did not initialize"

        present_verifier.start()
        present_sender.close()
        assert present_ready.wait(timeout=20), "present verifier did not initialize"

        writer.start()
        writer_sender.close()
        assert writer_ready.wait(timeout=20), "communication writer did not initialize"

        writer_start.set()
        assert delivery_inserted.wait(timeout=20), (
            "writer did not pause after inserting its uncommitted delivery"
        )

        unknown_start.set()
        assert unknown_begin.wait(timeout=10), "unknown verifier did not attempt BEGIN IMMEDIATE"
        assert unknown_receiver.poll(20), "busy verifier did not return UNKNOWN"
        unknown_result = unknown_receiver.recv()

        present_start.set()
        assert present_begin.wait(timeout=10), "present verifier did not attempt BEGIN IMMEDIATE"
        assert not present_receiver.poll(0.25), (
            "delivery evidence must not return while the provider effect is uncommitted"
        )
        assert writer.is_alive(), "writer must still hold its transaction before release"
        assert present_verifier.is_alive(), "verifier must remain blocked before writer commit"

        release_writer.set()
        assert writer_receiver.poll(30), "communication writer did not report its result"
        writer_result = writer_receiver.recv()
        assert present_receiver.poll(30), "present verifier did not report its result"
        present_result = present_receiver.recv()

        for process in processes:
            process.join(timeout=15)
            assert not process.is_alive(), "communication evidence worker did not exit"
            assert process.exitcode == 0
    finally:
        release_writer.set()
        for process in processes:
            if process.is_alive():
                process.terminate()
                process.join(timeout=5)
        unknown_receiver.close()
        present_receiver.close()
        writer_receiver.close()

    assert "error" not in unknown_result, unknown_result
    assert "error" not in writer_result, writer_result
    assert "error" not in present_result, present_result
    assert unknown_result["pid"] != writer_result["pid"]
    assert present_result["pid"] != writer_result["pid"]
    assert unknown_result["is_dry_run"] is True
    assert writer_result["is_dry_run"] is True
    assert present_result["is_dry_run"] is True
    assert unknown_result["state"] == DeliveryEvidenceState.UNKNOWN.value
    assert unknown_result["message"] is None

    expected_message = {
        "message_id": "message-cross-process",
        "thread_id": "thread-cross-process",
        "sender": "candidate@example.test",
        "recipient": "recruiter@example.test",
        "subject": "Sandbox opportunity",
        "body": "This message remains inside the sandbox.",
        "direction": MessageDirection.OUTBOUND.value,
        "created_at": "2026-11-19T00:00:00+00:00",
        "in_reply_to": None,
    }
    assert writer_result["message"] == expected_message
    assert present_result["state"] == DeliveryEvidenceState.PRESENT.value
    assert present_result["message"] == expected_message

    restarted = SQLiteDatabase(path)
    try:
        provider = SQLiteSandboxCommunicationProvider(restarted)
        evidence = provider.verify_delivery(operation_id)
        assert evidence.state == DeliveryEvidenceState.PRESENT
        assert evidence.message is not None
        assert evidence.message == CommunicationMessage(
            message_id="message-cross-process",
            thread_id="thread-cross-process",
            sender="candidate@example.test",
            recipient="recruiter@example.test",
            subject="Sandbox opportunity",
            body="This message remains inside the sandbox.",
            direction=MessageDirection.OUTBOUND,
            created_at=datetime(2026, 11, 19, tzinfo=timezone.utc),
        )
        assert provider.delivery_count(operation_id) == 1
        attempts = restarted.connection.execute(
            "SELECT outcome FROM sandbox_communication_attempts "
            "WHERE operation_id = ? ORDER BY attempt_no",
            (operation_id,),
        ).fetchall()
        assert attempts == [(SandboxCommunicationOutcome.SUCCESS.value,)]
        delivery = restarted.connection.execute(
            "SELECT action, replays FROM sandbox_communication_deliveries "
            "WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
        assert delivery == ("send", 0)
    finally:
        restarted.close()



def test_provider_returns_unknown_for_corrupt_or_unbound_delivery_evidence(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "corrupt-delivery-evidence.db"))
    provider = SQLiteSandboxCommunicationProvider(database)
    base = _message()

    orphaned = CommunicationMessage(
        **{**base.__dict__, "message_id": "message-orphaned"}
    )
    provider.send("send:orphaned", orphaned)
    database.connection.execute(
        "DELETE FROM sandbox_communication_intents WHERE operation_id = ?",
        ("send:orphaned",),
    )
    database.connection.commit()
    assert provider.verify_delivery("send:orphaned").state == DeliveryEvidenceState.UNKNOWN

    mismatched = CommunicationMessage(
        **{**base.__dict__, "message_id": "message-mismatched"}
    )
    provider.send("send:mismatched", mismatched)
    database.connection.execute(
        "UPDATE sandbox_communication_intents SET fingerprint = ? WHERE operation_id = ?",
        ("0" * 64, "send:mismatched"),
    )
    database.connection.commit()
    assert provider.verify_delivery("send:mismatched").state == DeliveryEvidenceState.UNKNOWN

    non_outbound = CommunicationMessage(
        **{**base.__dict__, "message_id": "message-non-outbound"}
    )
    provider.send("send:non-outbound", non_outbound)
    database.connection.execute(
        "UPDATE sandbox_communication_messages SET direction = ? WHERE message_id = ?",
        (MessageDirection.DRAFT.value, "message-non-outbound"),
    )
    database.connection.commit()
    assert provider.verify_delivery("send:non-outbound").state == DeliveryEvidenceState.UNKNOWN

    database.connection.execute("DROP TABLE sandbox_communication_deliveries")
    database.connection.commit()
    assert provider.verify_delivery("send:missing-table").state == DeliveryEvidenceState.UNKNOWN
    database.close()
