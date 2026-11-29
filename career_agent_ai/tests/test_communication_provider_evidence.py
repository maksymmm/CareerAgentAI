from __future__ import annotations

from datetime import datetime, timezone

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
    ("field", "changed_value"),
    [
        ("message_id", "message-other"),
        ("thread_id", "thread-other"),
        ("sender", "other-candidate@example.test"),
        ("recipient", "other-recruiter@example.test"),
        ("subject", "Changed subject"),
        ("body", "Changed body"),
        ("in_reply_to", "other-parent"),
    ],
)
def test_no_effect_operation_remains_bound_to_original_message_after_restart(
    tmp_path, field, changed_value
):
    path = str(tmp_path / "messages.db")
    first_plan_calls = []
    database = SQLiteDatabase(path)
    provider = SQLiteSandboxCommunicationProvider(
        database,
        lambda key, attempt: (
            first_plan_calls.append((key, attempt))
            or SandboxCommunicationOutcome.NO_EFFECT
        ),
    )
    original = _message()
    provider.draft(original)

    with pytest.raises(PreDeliveryCommunicationError, match="no delivery"):
        provider.send("send:evidence", original)
    assert first_plan_calls == [("send:evidence", 1)]
    assert provider.verify_delivery("send:evidence").state == DeliveryEvidenceState.ABSENT_CONFIRMED
    database.close()

    retry_plan_calls = []
    restarted = SQLiteDatabase(path)
    provider = SQLiteSandboxCommunicationProvider(
        restarted,
        lambda key, attempt: (
            retry_plan_calls.append((key, attempt))
            or SandboxCommunicationOutcome.SUCCESS
        ),
    )
    changed = CommunicationMessage(**{**original.__dict__, field: changed_value})
    with pytest.raises(PreDeliveryCommunicationError, match="different message intent"):
        provider.send("send:evidence", changed)

    assert retry_plan_calls == []
    assert provider.delivery_count("send:evidence") == 0
    assert restarted.connection.execute(
        "SELECT operation_id, attempt_no, outcome "
        "FROM sandbox_communication_attempts ORDER BY attempt_no"
    ).fetchall() == [("send:evidence", 1, "no_effect")]

    delivered = provider.send("send:evidence", original)
    assert delivered.direction == MessageDirection.OUTBOUND
    assert retry_plan_calls == [("send:evidence", 2)]
    assert provider.delivery_count("send:evidence") == 1
    assert restarted.connection.execute(
        "SELECT operation_id, attempt_no, outcome "
        "FROM sandbox_communication_attempts ORDER BY attempt_no"
    ).fetchall() == [
        ("send:evidence", 1, "no_effect"),
        ("send:evidence", 2, "success"),
    ]
    assert restarted.connection.execute(
        "SELECT replays FROM sandbox_communication_deliveries "
        "WHERE operation_id = ?",
        ("send:evidence",),
    ).fetchone() == (0,)
    restarted.close()


def test_reply_provider_binds_parent_snapshot_across_no_effect_restart(tmp_path):
    path = str(tmp_path / "reply-parent.sqlite")
    database = SQLiteDatabase(path)
    repository = SQLiteCommunicationRepository(database)
    parent = CommunicationMessage(
        **{
            **_message().__dict__,
            "message_id": "parent-evidence",
            "sender": "recruiter@example.test",
            "recipient": "candidate@example.test",
            "direction": MessageDirection.INBOUND,
        }
    )
    reply = CommunicationMessage(
        **{
            **_message().__dict__,
            "message_id": "reply-evidence",
            "in_reply_to": parent.message_id,
        }
    )
    repository.save(parent)
    first_provider = SQLiteSandboxCommunicationProvider(
        database,
        lambda _key, _attempt: SandboxCommunicationOutcome.NO_EFFECT,
    )

    with pytest.raises(PreDeliveryCommunicationError, match="no delivery"):
        first_provider.reply("reply:parent-bound", parent, reply)
    assert database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_communication_attempts WHERE operation_id = ?",
        ("reply:parent-bound",),
    ).fetchone()[0] == 1
    database.close()

    restarted = SQLiteDatabase(path)
    restarted_repository = SQLiteCommunicationRepository(restarted)
    current_parent = restarted_repository.get(parent.message_id)
    assert current_parent == parent
    outcome_calls = []
    second_provider = SQLiteSandboxCommunicationProvider(
        restarted,
        lambda key, attempt: outcome_calls.append((key, attempt))
        or SandboxCommunicationOutcome.SUCCESS,
    )

    delivered = second_provider.reply("reply:parent-bound", current_parent, reply)
    assert delivered.direction == MessageDirection.OUTBOUND
    assert outcome_calls == [("reply:parent-bound", 2)]
    assert restarted.connection.execute(
        "SELECT COUNT(*) FROM sandbox_communication_attempts WHERE operation_id = ?",
        ("reply:parent-bound",),
    ).fetchone()[0] == 2
    assert second_provider.delivery_count("reply:parent-bound") == 1

    restarted.connection.execute(
        "UPDATE communication_messages SET body = ? WHERE message_id = ?",
        ("Parent content changed after the confirmed no-effect attempt.", parent.message_id),
    )
    restarted.connection.commit()
    changed_parent = restarted_repository.get(parent.message_id)
    assert changed_parent is not None

    with pytest.raises(
        PreDeliveryCommunicationError,
        match="different parent snapshot",
    ):
        second_provider.reply("reply:parent-bound", changed_parent, reply)

    assert outcome_calls == [("reply:parent-bound", 2)]
    assert restarted.connection.execute(
        "SELECT COUNT(*) FROM sandbox_communication_attempts WHERE operation_id = ?",
        ("reply:parent-bound",),
    ).fetchone()[0] == 2
    assert second_provider.delivery_count("reply:parent-bound") == 1
    assert restarted.connection.execute(
        "SELECT replays FROM sandbox_communication_deliveries WHERE operation_id = ?",
        ("reply:parent-bound",),
    ).fetchone() == (0,)
    restarted.close()
def test_reply_provider_rejects_stale_parent_before_creating_intent(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "stale-reply-parent.sqlite"))
    repository = SQLiteCommunicationRepository(database)
    parent = CommunicationMessage(
        **{
            **_message().__dict__,
            "message_id": "parent-stale",
            "sender": "recruiter@example.test",
            "recipient": "candidate@example.test",
            "direction": MessageDirection.INBOUND,
        }
    )
    reply = CommunicationMessage(
        **{
            **_message().__dict__,
            "message_id": "reply-stale",
            "in_reply_to": parent.message_id,
        }
    )
    repository.save(parent)
    database.connection.execute(
        "UPDATE communication_messages SET body = ? WHERE message_id = ?",
        ("Changed after the adapter read the parent.", parent.message_id),
    )
    database.connection.commit()
    outcome_calls = []
    provider = SQLiteSandboxCommunicationProvider(
        database,
        lambda key, attempt: outcome_calls.append((key, attempt))
        or SandboxCommunicationOutcome.SUCCESS,
    )

    with pytest.raises(
        PreDeliveryCommunicationError,
        match="changed before provider delivery",
    ):
        provider.reply("reply:stale-parent", parent, reply)

    assert outcome_calls == []
    assert database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_communication_intents WHERE operation_id = ?",
        ("reply:stale-parent",),
    ).fetchone()[0] == 0
    assert database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_communication_attempts WHERE operation_id = ?",
        ("reply:stale-parent",),
    ).fetchone()[0] == 0
    database.close()


def test_reply_provider_fails_closed_for_legacy_unbound_operation(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "legacy-reply.sqlite"))
    repository = SQLiteCommunicationRepository(database)
    parent = CommunicationMessage(
        **{
            **_message().__dict__,
            "message_id": "parent-legacy",
            "sender": "recruiter@example.test",
            "recipient": "candidate@example.test",
            "direction": MessageDirection.INBOUND,
        }
    )
    reply = CommunicationMessage(
        **{
            **_message().__dict__,
            "message_id": "reply-legacy",
            "in_reply_to": parent.message_id,
        }
    )
    repository.save(parent)
    provider = SQLiteSandboxCommunicationProvider(database)
    database.connection.execute(
        "INSERT INTO sandbox_communication_intents VALUES (?, ?)",
        ("reply:legacy-unbound", "legacy-fingerprint"),
    )
    database.connection.commit()
    outcome_calls = []
    provider._plan = (
        lambda key, attempt: outcome_calls.append((key, attempt))
        or SandboxCommunicationOutcome.SUCCESS
    )

    with pytest.raises(
        PreDeliveryCommunicationError,
        match="Legacy reply operation has no durable parent binding",
    ):
        provider.reply("reply:legacy-unbound", parent, reply)

    assert outcome_calls == []
    assert database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_communication_attempts WHERE operation_id = ?",
        ("reply:legacy-unbound",),
    ).fetchone()[0] == 0
    assert provider.delivery_count("reply:legacy-unbound") == 0
    database.close()


def test_reply_provider_replays_only_with_the_same_parent_snapshot(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "reply-replay.sqlite"))
    repository = SQLiteCommunicationRepository(database)
    parent = CommunicationMessage(
        **{
            **_message().__dict__,
            "message_id": "parent-replay",
            "sender": "recruiter@example.test",
            "recipient": "candidate@example.test",
            "direction": MessageDirection.INBOUND,
        }
    )
    reply = CommunicationMessage(
        **{
            **_message().__dict__,
            "message_id": "reply-replay",
            "in_reply_to": parent.message_id,
        }
    )
    repository.save(parent)
    provider = SQLiteSandboxCommunicationProvider(database)

    delivered = provider.reply("reply:stable-parent", parent, reply)
    replayed = provider.reply("reply:stable-parent", parent, reply)

    assert delivered.direction == MessageDirection.OUTBOUND
    assert replayed == delivered
    assert provider.delivery_count("reply:stable-parent") == 1
    assert database.connection.execute(
        "SELECT replays FROM sandbox_communication_deliveries WHERE operation_id = ?",
        ("reply:stable-parent",),
    ).fetchone() == (1,)

    database.connection.execute(
        "UPDATE communication_messages SET body = ? WHERE message_id = ?",
        ("Parent changed after the successful reply.", parent.message_id),
    )
    database.connection.commit()
    changed_parent = repository.get(parent.message_id)
    assert changed_parent is not None
    with pytest.raises(
        PreDeliveryCommunicationError,
        match="different parent snapshot",
    ):
        provider.reply("reply:stable-parent", changed_parent, reply)

    assert provider.delivery_count("reply:stable-parent") == 1
    assert database.connection.execute(
        "SELECT replays FROM sandbox_communication_deliveries WHERE operation_id = ?",
        ("reply:stable-parent",),
    ).fetchone() == (1,)
    database.close()


def test_service_reply_rechecks_parent_after_concurrent_writer_commits(tmp_path):
    """A parent change after adapter read must win before provider intent is written."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    path = str(tmp_path / "reply-parent-writer-race.sqlite")
    parent = CommunicationMessage(
        **{
            **_message().__dict__,
            "message_id": "parent-writer-race",
            "sender": "recruiter@example.test",
            "recipient": "candidate@example.test",
            "direction": MessageDirection.INBOUND,
        }
    )
    reply = CommunicationMessage(
        **{
            **_message().__dict__,
            "message_id": "reply-writer-race",
            "thread_id": parent.thread_id,
            "sender": parent.recipient,
            "recipient": parent.sender,
            "subject": "Re: " + parent.subject,
            "direction": MessageDirection.DRAFT,
            "in_reply_to": parent.message_id,
        }
    )

    setup = SQLiteDatabase(path)
    setup_messages = SQLiteCommunicationRepository(setup)
    setup_messages.save(parent)
    setup_provider = SQLiteSandboxCommunicationProvider(setup)
    setup_provider._save_message(parent)
    setup.close()

    provider_reply_started = Event()
    allow_provider = Event()
    provider_begin_started = Event()
    plan_calls = []

    def plan(operation_id, attempt_no):
        plan_calls.append((operation_id, attempt_no))
        return SandboxCommunicationOutcome.SUCCESS

    class PausingProvider(SQLiteSandboxCommunicationProvider):
        def reply(self, operation_id, supplied_parent, supplied_reply):
            provider_reply_started.set()
            if not allow_provider.wait(timeout=10):
                raise AssertionError("The competing writer was not released.")
            return super().reply(operation_id, supplied_parent, supplied_reply)

        def _begin(self):
            provider_begin_started.set()
            return super()._begin()

    operation_id = "reply:parent-writer-race"

    def execute_reply():
        database = SQLiteDatabase(path)
        provider = PausingProvider(database, plan)
        messages = SQLiteCommunicationRepository(database)
        operations = SQLiteExternalActionOperationRepository(database)
        external = ExternalActionService(
            operations,
            CommunicationService.action_adapter(provider, messages),
        )
        service = CommunicationService(
            messages, provider, external, require_provider_evidence=True
        )
        try:
            result = service.reply(
                operation_id,
                parent.message_id,
                reply,
                human_approved=True,
            )
            operation = operations.get(operation_id)
            return (
                result,
                list(provider.calls),
                None if operation is None else operation.status,
            )
        finally:
            database.close()

    writer = SQLiteDatabase(path)
    changed_body = "Concurrent writer changed the parent before provider lock."
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(execute_reply)
            try:
                # The service has read the parent, persisted the reply, prepared
                # the operation, and claimed the draft before provider.reply().
                assert provider_reply_started.wait(timeout=5)
                writer.connection.execute("BEGIN IMMEDIATE")
                writer.connection.execute(
                    "UPDATE communication_messages SET body = ? WHERE message_id = ?",
                    (changed_body, parent.message_id),
                )
                allow_provider.set()

                # The provider must wait for the competing writer, then validate
                # the newly committed parent inside its own BEGIN IMMEDIATE.
                assert provider_begin_started.wait(timeout=5)
                assert not future.done()
                writer.connection.commit()
                result, provider_calls, operation_status = future.result(timeout=10)
            finally:
                allow_provider.set()
                if writer.connection.in_transaction:
                    writer.connection.rollback()
                if not future.done():
                    try:
                        future.result(timeout=10)
                    except Exception:
                        pass

        assert result is None
        assert provider_calls == []
        assert plan_calls == []
        assert operation_status == ExternalActionStatus.FAILED

        verification = SQLiteDatabase(path)
        try:
            messages = SQLiteCommunicationRepository(verification)
            operations = SQLiteExternalActionOperationRepository(verification)
            assert messages.get(parent.message_id).body == changed_body
            assert messages.get(reply.message_id) == reply
            assert verification.connection.execute(
                "SELECT delivery_operation_id FROM communication_messages "
                "WHERE message_id = ?",
                (reply.message_id,),
            ).fetchone() == (None,)
            assert operations.get(operation_id).status == ExternalActionStatus.FAILED

            for table in (
                "sandbox_communication_intents",
                "sandbox_communication_attempts",
                "sandbox_communication_deliveries",
                "sandbox_communication_reply_parents",
            ):
                assert verification.connection.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE operation_id = ?",
                    (operation_id,),
                ).fetchone() == (0,)

            assert verification.connection.execute(
                "SELECT COUNT(*) FROM sandbox_communication_messages "
                "WHERE message_id = ?",
                (reply.message_id,),
            ).fetchone() == (0,)
        finally:
            verification.close()
    finally:
        writer.close()
