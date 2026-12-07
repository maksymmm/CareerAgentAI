from __future__ import annotations

import sqlite3
import threading
import time

import pytest

from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase


def test_database_uses_bounded_default_busy_timeout():
    database = SQLiteDatabase()
    try:
        milliseconds = database.connection.execute("PRAGMA busy_timeout").fetchone()[0]
        assert milliseconds == 30_000
    finally:
        database.close()


def test_custom_busy_timeout_applies_to_read_write_and_read_only_connections(tmp_path):
    path = tmp_path / "timeout.sqlite"
    writable = SQLiteDatabase(str(path), timeout=0.125)
    try:
        assert writable.connection.execute("PRAGMA busy_timeout").fetchone()[0] == 125
        writable.connection.execute("CREATE TABLE sample (value INTEGER)")
        writable.connection.commit()
    finally:
        writable.close()

    readonly = SQLiteDatabase.open_read_only(str(path), timeout=0.25)
    try:
        assert readonly.connection.execute("PRAGMA busy_timeout").fetchone()[0] == 250
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            readonly.connection.execute("INSERT INTO sample VALUES (1)")
    finally:
        readonly.close()


@pytest.mark.parametrize(
    "timeout",
    [True, -0.01, float("nan"), float("inf"), "5", 10**1000, 300.0001],
)
def test_invalid_busy_timeout_is_rejected(timeout, tmp_path):
    with pytest.raises(ValueError, match="between 0 and 300"):
        SQLiteDatabase(str(tmp_path / "invalid.sqlite"), timeout=timeout)
    with pytest.raises(ValueError, match="between 0 and 300"):
        SQLiteDatabase.open_read_only(":memory:", timeout=timeout)


def test_writer_waits_within_configured_busy_timeout_then_acquires_lock(tmp_path):
    path = str(tmp_path / "contended.sqlite")
    holder = SQLiteDatabase(path, timeout=1)
    holder.connection.execute("CREATE TABLE sample (value INTEGER)")
    holder.connection.commit()
    holder.connection.execute("BEGIN IMMEDIATE")

    started = threading.Event()
    outcome: list[str] = []

    def contender() -> None:
        database = SQLiteDatabase(path, timeout=2)
        try:
            started.set()
            database.connection.execute("BEGIN IMMEDIATE")
            database.connection.execute("INSERT INTO sample VALUES (7)")
            database.connection.commit()
            outcome.append("acquired")
        except Exception as exc:
            outcome.append(type(exc).__name__ + ": " + str(exc))
        finally:
            database.close()

    worker = threading.Thread(target=contender)
    worker.start()
    assert started.wait(timeout=2)
    time.sleep(0.1)
    holder.connection.commit()
    worker.join(timeout=3)
    try:
        assert not worker.is_alive()
        assert outcome == ["acquired"]
        assert holder.connection.execute("SELECT value FROM sample").fetchone() == (7,)
    finally:
        holder.close()


def test_maximum_busy_timeout_is_enforced_without_sqlite_overflow(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "maximum.sqlite"), timeout=300)
    try:
        assert database.connection.execute("PRAGMA busy_timeout").fetchone()[0] == 300_000
    finally:
        database.close()

    with pytest.raises(ValueError, match="between 0 and 300"):
        SQLiteDatabase(str(tmp_path / "too-large.sqlite"), timeout=301)
