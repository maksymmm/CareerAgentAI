from __future__ import annotations

import multiprocessing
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


def _message() -> CommunicationMessage:
    return CommunicationMessage(
        message_id="message-single-delivery",
        thread_id="thread-single-delivery",
        sender="candidate@example.test",
        recipient="employer@example.test",
        subject="Sandbox reply",
        body="This message stays inside the local sandbox.",
        direction=MessageDirection.DRAFT,
        created_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
    )


def test_new_operation_id_cannot_deliver_an_already_delivered_message(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "message-uniqueness.sqlite"))
    plan_calls: list[tuple[str, int]] = []
    provider = SQLiteSandboxCommunicationProvider(
        database,
        lambda key, attempt: plan_calls.append((key, attempt))
        or SandboxCommunicationOutcome.SUCCESS,
    )
    message = _message()
    provider.draft(message)

    delivered = provider.send("send:first", message)
    assert delivered.direction == MessageDirection.OUTBOUND

    with pytest.raises(
        PreDeliveryCommunicationError, match="already has a delivery"
    ):
        provider.send("send:second", message)

    assert database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_communication_intents WHERE operation_id = ?",
        ("send:second",),
    ).fetchone() == (0,)
    assert database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_communication_attempts WHERE operation_id = ?",
        ("send:second",),
    ).fetchone() == (0,)
    assert database.connection.execute(
        "SELECT COUNT(*) FROM sandbox_communication_deliveries WHERE message_id = ?",
        (message.message_id,),
    ).fetchone() == (1,)
    assert plan_calls == [("send:first", 1)]
    assert provider.calls.count(("send", "send:first")) == 1
    assert ("send", "send:second") not in provider.calls
    assert database.connection.in_transaction is False

    replayed = provider.send("send:first", message)
    assert replayed == delivered
    assert database.connection.execute(
        "SELECT replays FROM sandbox_communication_deliveries WHERE operation_id = ?",
        ("send:first",),
    ).fetchone() == (1,)
    assert plan_calls == [("send:first", 1)]
    database.close()


def _send_in_process(
    path,
    operation_id,
    message,
    block_plan,
    plan_entered,
    release_plan,
    begin_attempted,
    plan_called,
    results,
):
    database = SQLiteDatabase(str(path))

    def plan(_key, _attempt):
        plan_called.set()
        if block_plan:
            plan_entered.set()
            if not release_plan.wait(timeout=15):
                raise TimeoutError("The test did not release the first provider.")
        return SandboxCommunicationOutcome.SUCCESS

    provider = SQLiteSandboxCommunicationProvider(database, plan)
    if begin_attempted is not None:
        database.connection.set_trace_callback(
            lambda statement: (
                begin_attempted.set()
                if statement.strip().upper() == "BEGIN IMMEDIATE"
                else None
            )
        )
    try:
        delivered = provider.send(operation_id, message)
        results.put(
            (
                operation_id,
                "delivered",
                delivered.direction.value,
                provider.calls.count(("send", operation_id)),
            )
        )
    except PreDeliveryCommunicationError as exc:
        results.put(
            (
                operation_id,
                "rejected",
                str(exc),
                provider.calls.count(("send", operation_id)),
            )
        )
    except Exception as exc:
        results.put(
            (
                operation_id,
                "error",
                f"{type(exc).__name__}: {exc}",
                provider.calls.count(("send", operation_id)),
            )
        )
    finally:
        database.close()


def test_different_operation_ids_share_one_message_delivery_across_processes(
    tmp_path,
):
    path = tmp_path / "message-process-uniqueness.sqlite"
    database = SQLiteDatabase(str(path))
    provider = SQLiteSandboxCommunicationProvider(database)
    message = _message()
    provider.draft(message)
    database.close()

    context = multiprocessing.get_context("spawn")
    first_plan_entered = context.Event()
    release_first = context.Event()
    first_plan_called = context.Event()
    second_begin_attempted = context.Event()
    second_plan_called = context.Event()
    results = context.Queue()

    first = context.Process(
        target=_send_in_process,
        args=(
            str(path),
            "send:process-first",
            message,
            True,
            first_plan_entered,
            release_first,
            None,
            first_plan_called,
            results,
        ),
    )
    second = context.Process(
        target=_send_in_process,
        args=(
            str(path),
            "send:process-second",
            message,
            False,
            None,
            None,
            second_begin_attempted,
            second_plan_called,
            results,
        ),
    )

    try:
        first.start()
        assert first_plan_entered.wait(timeout=10)
        second.start()
        assert second_begin_attempted.wait(timeout=10)
        assert second.is_alive()
        release_first.set()

        first.join(timeout=15)
        second.join(timeout=15)
        assert first.exitcode == 0
        assert second.exitcode == 0

        outcomes = [results.get(timeout=5), results.get(timeout=5)]
        by_operation = {item[0]: item[1:] for item in outcomes}
        assert by_operation["send:process-first"] == ("delivered", "outbound", 1)
        assert by_operation["send:process-second"][0] == "rejected"
        assert "already has a delivery" in by_operation["send:process-second"][1]
        assert by_operation["send:process-second"][2] == 0
        assert first_plan_called.is_set()
        assert not second_plan_called.is_set()
    finally:
        release_first.set()
        for process in (first, second):
            if process.pid is not None:
                if process.is_alive():
                    process.terminate()
                process.join()
        results.close()
        results.join_thread()

    observed = SQLiteDatabase.open_read_only(str(path))
    try:
        connection = observed.connection
        assert connection.execute(
            "SELECT COUNT(*) FROM sandbox_communication_intents "
            "WHERE operation_id IN (?, ?)",
            ("send:process-first", "send:process-second"),
        ).fetchone() == (1,)
        assert connection.execute(
            "SELECT COUNT(*) FROM sandbox_communication_attempts "
            "WHERE operation_id IN (?, ?)",
            ("send:process-first", "send:process-second"),
        ).fetchone() == (1,)
        assert connection.execute(
            "SELECT operation_id, replays FROM sandbox_communication_deliveries "
            "WHERE message_id = ?",
            (message.message_id,),
        ).fetchall() == [("send:process-first", 0)]
        assert connection.execute(
            "SELECT direction FROM sandbox_communication_messages WHERE message_id = ?",
            (message.message_id,),
        ).fetchone() == ("outbound",)
    finally:
        observed.close()
