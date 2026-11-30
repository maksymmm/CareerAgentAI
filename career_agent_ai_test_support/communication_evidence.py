"""Spawn-safe workers for cross-process communication evidence regressions."""

from __future__ import annotations

import os
from datetime import datetime, timezone

from career_agent_ai.application.communication.models import (
    CommunicationMessage,
    MessageDirection,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_sandbox_communication_provider import (
    SQLiteSandboxCommunicationProvider,
)


def _message() -> CommunicationMessage:
    return CommunicationMessage(
        message_id="message-cross-process",
        thread_id="thread-cross-process",
        sender="candidate@example.test",
        recipient="recruiter@example.test",
        subject="Sandbox opportunity",
        body="This message remains inside the sandbox.",
        direction=MessageDirection.DRAFT,
        created_at=datetime(2026, 11, 19, tzinfo=timezone.utc),
    )


def _message_snapshot(message: CommunicationMessage) -> dict[str, str | None]:
    return {
        "message_id": message.message_id,
        "thread_id": message.thread_id,
        "sender": message.sender,
        "recipient": message.recipient,
        "subject": message.subject,
        "body": message.body,
        "direction": message.direction.value,
        "created_at": message.created_at.isoformat(),
        "in_reply_to": message.in_reply_to,
    }


def send_with_uncommitted_delivery_process(
    database_path,
    ready_event,
    start_event,
    delivery_inserted_event,
    release_event,
    result_connection,
    operation_id,
):
    """Pause the provider after inserting a delivery but before its commit."""
    database = None
    try:
        database = SQLiteDatabase(str(database_path))
        provider = SQLiteSandboxCommunicationProvider(database)

        def pause_before_commit():
            delivery_inserted_event.set()
            if not release_event.wait(timeout=30):
                raise TimeoutError("communication writer was not released")
            return 0

        database.connection.create_function(
            "pause_communication_delivery_commit", 0, pause_before_commit
        )
        database.connection.execute(
            "CREATE TRIGGER pause_communication_delivery_insert "
            "AFTER INSERT ON sandbox_communication_deliveries "
            "BEGIN SELECT pause_communication_delivery_commit(); END"
        )
        database.connection.commit()
        ready_event.set()
        if not start_event.wait(timeout=20):
            raise TimeoutError("communication writer was not started")

        delivered = provider.send(operation_id, _message())
        result_connection.send(
            {
                "pid": os.getpid(),
                "is_dry_run": provider.is_dry_run,
                "message": _message_snapshot(delivered),
            }
        )
    except BaseException as exc:
        result_connection.send({"error": f"{type(exc).__name__}: {exc}"})
        raise
    finally:
        if database is not None:
            database.close()
        result_connection.close()


def verify_delivery_process(
    database_path,
    ready_event,
    start_event,
    begin_attempted_event,
    result_connection,
    operation_id,
    busy_timeout_ms,
):
    """Read delivery evidence using an independent SQLite connection."""
    database = None
    try:
        database = SQLiteDatabase(str(database_path))
        provider = SQLiteSandboxCommunicationProvider(database)
        database.connection.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")

        def trace(statement):
            if statement.strip().upper().startswith("BEGIN IMMEDIATE"):
                begin_attempted_event.set()

        database.connection.set_trace_callback(trace)
        ready_event.set()
        if not start_event.wait(timeout=20):
            raise TimeoutError("communication verifier was not started")

        evidence = provider.verify_delivery(operation_id)
        result_connection.send(
            {
                "pid": os.getpid(),
                "is_dry_run": provider.is_dry_run,
                "state": evidence.state.value,
                "message": (
                    None if evidence.message is None
                    else _message_snapshot(evidence.message)
                ),
            }
        )
    except BaseException as exc:
        result_connection.send({"error": f"{type(exc).__name__}: {exc}"})
        raise
    finally:
        if database is not None:
            database.close()
        result_connection.close()
