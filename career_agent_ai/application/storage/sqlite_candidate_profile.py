"""Durable, owner-scoped candidate profile storage."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import unquote, urlsplit

from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase


MAX_PROFILE_LENGTH = 12_000
MAX_PROFILE_VERSION = (1 << 63) - 1


class CandidateProfileConflictError(Exception):
    """Raised when a profile update is based on a stale version."""


class SQLiteCandidateProfileRepository:
    """Persist one validated profile per candidate with optimistic concurrency."""

    def __init__(self, database_path: str) -> None:
        self._database_path = database_path

    @staticmethod
    def validate_profile_text(value: object) -> str:
        """Normalize and validate candidate-authored profile text."""
        if not isinstance(value, str):
            raise TypeError("profile_text must be text.")
        normalized = value.replace("\r\n", "\n").replace("\r", "\n").strip()
        if not normalized:
            raise ValueError("profile_text must not be empty.")
        if len(normalized) > MAX_PROFILE_LENGTH:
            raise ValueError("profile_text exceeds the 12000-character limit.")
        if any(ord(char) < 32 and char not in "\n\t" for char in normalized):
            raise ValueError("profile_text contains forbidden control characters.")
        if any(0xD800 <= ord(char) <= 0xDFFF for char in normalized):
            raise ValueError("profile_text contains invalid Unicode.")
        normalized.encode("utf-8", errors="strict")
        return normalized

    @staticmethod
    def _validate_version(value: object) -> int:
        """Validate a non-negative SQLite-safe profile version."""
        if type(value) is not int or not 0 <= value <= MAX_PROFILE_VERSION:
            raise ValueError("expected_version must be a non-negative SQLite integer.")
        return value

    def get(self, *, user_id: str) -> dict[str, object]:
        """Return the candidate's profile or a version-zero empty snapshot."""
        if self._database_is_missing():
            return self._empty_snapshot()
        database = SQLiteDatabase.open_read_only(self._database_path)
        try:
            try:
                row = database.connection.execute(
                    "SELECT profile_text, version, updated_at "
                    "FROM candidate_profiles WHERE user_id = ?",
                    (user_id,),
                ).fetchone()
            except sqlite3.OperationalError as exc:
                if "no such table: candidate_profiles" in str(exc).casefold():
                    return self._empty_snapshot()
                raise
            if row is None:
                return self._empty_snapshot()
            return {
                "schema_version": 1,
                "profile_text": str(row[0]),
                "version": int(row[1]),
                "updated_at": str(row[2]),
            }
        finally:
            database.close()

    def save(
        self, *, user_id: str, profile_text: object, expected_version: object
    ) -> dict[str, object]:
        """Atomically save a profile only when its observed version is current."""
        profile = self.validate_profile_text(profile_text)
        version = self._validate_version(expected_version)
        database = SQLiteDatabase(self._database_path, timeout=0)
        connection = database.connection
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS candidate_profiles (
                    user_id TEXT PRIMARY KEY NOT NULL,
                    profile_text TEXT NOT NULL,
                    version INTEGER NOT NULL CHECK(version >= 1),
                    updated_at TEXT NOT NULL
                )
                """
            )
            row = connection.execute(
                "SELECT version FROM candidate_profiles WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            current_version = 0 if row is None else int(row[0])
            if current_version != version:
                raise CandidateProfileConflictError(
                    "candidate profile changed; reload before saving."
                )
            if current_version >= MAX_PROFILE_VERSION:
                raise ValueError("candidate profile version limit reached.")
            next_version = current_version + 1
            updated_at = datetime.now(timezone.utc).isoformat()
            connection.execute(
                """
                INSERT INTO candidate_profiles(user_id, profile_text, version, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    profile_text = excluded.profile_text,
                    version = excluded.version,
                    updated_at = excluded.updated_at
                """,
                (user_id, profile, next_version, updated_at),
            )
            connection.commit()
            return {
                "schema_version": 1,
                "profile_text": profile,
                "version": next_version,
                "updated_at": updated_at,
            }
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            database.close()

    def _database_is_missing(self) -> bool:
        """Detect a missing plain or local file-URI database without creating it."""
        if not self._database_path.startswith("file:"):
            return not Path(self._database_path).exists()
        parsed = urlsplit(self._database_path)
        if parsed.netloc not in {"", "localhost"}:
            return False
        target = unquote(parsed.path)
        return bool(target) and not Path(target).exists()

    @staticmethod
    def _empty_snapshot() -> dict[str, object]:
        """Return the canonical empty profile representation."""
        return {
            "schema_version": 1,
            "profile_text": "",
            "version": 0,
            "updated_at": None,
        }
