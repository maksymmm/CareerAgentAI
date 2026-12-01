"""Direct input-contract regressions for the durable sandbox communication provider."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone

import pytest

from career_agent_ai.application.communication import (
    CommunicationMessage,
    MessageDirection,
    PreDeliveryCommunicationError,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_sandbox_communication_provider import (
    SandboxCommunicationOutcome,
    SQLiteSandboxCommunicationProvider,
)


def _message(direction: MessageDirection = MessageDirection.DRAFT) -> CommunicationMessage:
    return CommunicationMessage(
        message_id="provider-message",
        thread_id="provider-thread",
        sender="candidate@example.test",
        recipient="employer@example.test",
        subject="Sandbox application",
        body="This message remains in the local sandbox.",
        direction=direction,
        created_at=datetime(2026, 11, 30, tzinfo=timezone.utc),
    )


def _counts(database: SQLiteDatabase, operation_id: str) -> tuple[int, int, int]:
    return tuple(
        database.connection.execute(
            f"SELECT COUNT(*) FROM {table} WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()[0]
        for table in (
            "sandbox_communication_intents",
            "sandbox_communication_attempts",
            "sandbox_communication_deliveries",
        )
    )


@pytest.mark.parametrize(
    "direction",
    [MessageDirection.INBOUND, MessageDirection.OUTBOUND],
)
def test_non_draft_message_cannot_create_a_delivery_or_consume_the_plan(
    tmp_path, direction
):
    database = SQLiteDatabase(str(tmp_path / "communication-input.sqlite"))
    plan_calls: list[tuple[str, int]] = []
    provider = SQLiteSandboxCommunicationProvider(
        database,
        lambda key, attempt: plan_calls.append((key, attempt))
        or SandboxCommunicationOutcome.SUCCESS,
    )

    with pytest.raises(PreDeliveryCommunicationError, match="draft|inbound"):
        provider.send("send:non-draft", _message(direction))

    assert _counts(database, "send:non-draft") == (0, 0, 0)
    assert plan_calls == []
    assert provider.calls == []
    assert database.connection.in_transaction is False
    database.close()


def test_malformed_message_is_rejected_before_provider_transaction(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "communication-malformed.sqlite"))
    provider = SQLiteSandboxCommunicationProvider(database)

    with pytest.raises(PreDeliveryCommunicationError, match="validated communication"):
        provider.send("send:malformed", object())

    assert _counts(database, "send:malformed") == (0, 0, 0)
    assert provider.calls == []
    assert database.connection.in_transaction is False
    database.close()


def test_outbound_message_is_allowed_only_to_replay_matching_delivery(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "communication-outbound-replay.sqlite"))
    plan_calls: list[tuple[str, int]] = []
    provider = SQLiteSandboxCommunicationProvider(
        database,
        lambda key, attempt: plan_calls.append((key, attempt))
        or SandboxCommunicationOutcome.SUCCESS,
    )
    operation_id = "send:outbound-replay"

    delivered = provider.send(operation_id, _message())
    assert delivered.direction == MessageDirection.OUTBOUND
    assert _counts(database, operation_id) == (1, 1, 1)

    replayed = provider.send(operation_id, delivered)
    assert replayed == delivered
    assert _counts(database, operation_id) == (1, 1, 1)
    assert database.connection.execute(
        "SELECT replays FROM sandbox_communication_deliveries WHERE operation_id = ?",
        (operation_id,),
    ).fetchone() == (1,)
    assert plan_calls == [(operation_id, 1)]

    with pytest.raises(PreDeliveryCommunicationError, match="inbound"):
        provider.send(
            operation_id,
            replace(delivered, direction=MessageDirection.INBOUND),
        )
    assert database.connection.execute(
        "SELECT replays FROM sandbox_communication_deliveries WHERE operation_id = ?",
        (operation_id,),
    ).fetchone() == (1,)
    assert plan_calls == [(operation_id, 1)]
    database.close()


def test_outbound_snapshot_cannot_retry_a_confirmed_no_effect(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "communication-no-effect-outbound.sqlite"))
    plan_calls: list[tuple[str, int]] = []
    provider = SQLiteSandboxCommunicationProvider(
        database,
        lambda key, attempt: plan_calls.append((key, attempt))
        or SandboxCommunicationOutcome.NO_EFFECT,
    )
    operation_id = "send:no-effect-outbound"
    draft = _message()

    with pytest.raises(PreDeliveryCommunicationError, match="no delivery"):
        provider.send(operation_id, draft)
    assert _counts(database, operation_id) == (1, 1, 0)

    with pytest.raises(PreDeliveryCommunicationError, match="draft"):
        provider.send(operation_id, replace(draft, direction=MessageDirection.OUTBOUND))

    assert _counts(database, operation_id) == (1, 1, 0)
    assert database.connection.execute(
        "SELECT attempt_no, outcome FROM sandbox_communication_attempts WHERE operation_id = ?",
        (operation_id,),
    ).fetchall() == [(1, "no_effect")]
    assert plan_calls == [(operation_id, 1)]
    assert database.connection.in_transaction is False
    database.close()
