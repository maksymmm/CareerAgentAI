from __future__ import annotations

import sqlite3
from urllib.parse import quote

import pytest

from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase


def _database_uri(path, query: str) -> str:
    return f"file:{quote(str(path), safe='/')}?{query}"


@pytest.mark.parametrize("mode", ["rw", "rwc", "memory"])
def test_read_only_open_rejects_non_read_only_uri_mode(tmp_path, mode):
    path = tmp_path / "existing.sqlite"
    writable = SQLiteDatabase(str(path))
    try:
        writable.connection.execute("CREATE TABLE sample (value INTEGER)")
        writable.connection.commit()
    finally:
        writable.close()

    with pytest.raises(ValueError, match="must use mode=ro"):
        SQLiteDatabase.open_read_only(_database_uri(path, f"mode={mode}"))


def test_read_only_open_rejects_conflicting_duplicate_modes(tmp_path):
    path = tmp_path / "existing.sqlite"
    writable = SQLiteDatabase(str(path))
    writable.close()

    with pytest.raises(ValueError, match="must use mode=ro"):
        SQLiteDatabase.open_read_only(_database_uri(path, "mode=ro&mode=rw"))


def test_read_only_open_normalizes_duplicate_ro_and_preserves_other_uri_options(tmp_path):
    path = tmp_path / "existing.sqlite"
    writable = SQLiteDatabase(str(path))
    try:
        writable.connection.execute("CREATE TABLE sample (value INTEGER)")
        writable.connection.commit()
    finally:
        writable.close()

    readonly = SQLiteDatabase.open_read_only(
        _database_uri(path, "cache=private&mode=ro&mode=ro")
    )
    try:
        assert readonly.connection.execute("SELECT COUNT(*) FROM sample").fetchone() == (0,)
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            readonly.connection.execute("INSERT INTO sample VALUES (1)")
    finally:
        readonly.close()
