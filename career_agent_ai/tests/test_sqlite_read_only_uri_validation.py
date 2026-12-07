from __future__ import annotations

import sqlite3
from urllib.parse import quote

import pytest

from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase


def _existing_database(path):
    database = SQLiteDatabase(str(path))
    try:
        database.connection.execute("CREATE TABLE sample (value INTEGER)")
        database.connection.commit()
    finally:
        database.close()


def _uri(path, query=""):
    suffix = f"?{query}" if query else ""
    return f"file:{quote(str(path), safe='/')}{suffix}"


@pytest.mark.parametrize("mode", ["rw", "rwc", "memory", "", "ro\u0026mode=rw"])
def test_read_only_uri_rejects_writable_or_empty_modes(tmp_path, mode):
    path = tmp_path / "existing.sqlite"
    _existing_database(path)
    with pytest.raises(ValueError, match="must use mode=ro"):
        SQLiteDatabase.open_read_only(_uri(path, f"mode={mode}"))


def test_read_only_uri_rejects_conflicting_duplicate_modes(tmp_path):
    path = tmp_path / "existing.sqlite"
    _existing_database(path)
    with pytest.raises(ValueError, match="must use mode=ro"):
        SQLiteDatabase.open_read_only(_uri(path, "mode=ro&mode=rw"))


def test_read_only_uri_normalizes_duplicate_ro_and_preserves_options(tmp_path):
    path = tmp_path / "existing.sqlite"
    _existing_database(path)
    database = SQLiteDatabase.open_read_only(_uri(path, "cache=private&mode=ro&mode=ro"))
    try:
        assert database.connection.execute("SELECT COUNT(*) FROM sample").fetchone() == (0,)
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            database.connection.execute("INSERT INTO sample VALUES (1)")
    finally:
        database.close()


def test_read_only_uri_without_mode_adds_ro(tmp_path):
    path = tmp_path / "existing.sqlite"
    _existing_database(path)
    database = SQLiteDatabase.open_read_only(_uri(path, "cache=private"))
    try:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            database.connection.execute("INSERT INTO sample VALUES (1)")
    finally:
        database.close()


def test_read_only_rejects_memory_path(tmp_path):
    with pytest.raises(ValueError, match="durable database path"):
        SQLiteDatabase.open_read_only(":memory:")


@pytest.mark.parametrize(
    "query",
    ["%6Dode=rw", "mode=%72w", "%6Dode=%72w", "mode=ro&%6Dode=rw"],
)
def test_read_only_uri_rejects_percent_encoded_writable_modes(tmp_path, query):
    path = tmp_path / "existing.sqlite"
    _existing_database(path)
    with pytest.raises(ValueError, match="must use mode=ro"):
        SQLiteDatabase.open_read_only(_uri(path, query))
