"""Durable, owner-scoped candidate resume documents."""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase


MAX_RESUME_TITLE_LENGTH = 120
MAX_RESUME_TEXT_LENGTH = 50_000
MAX_RESUME_VERSION = (1 << 63) - 1
MAX_ACTIVE_RESUMES = 50


class CandidateResumeConflictError(Exception):
    """Raised when a resume update is based on a stale version."""


class CandidateResumeNotFoundError(Exception):
    """Raised when a resume is missing, archived, or owned by another user."""


class SQLiteCandidateResumeRepository:
    """Persist bounded resume documents with candidate ownership and version fences."""

    def __init__(self, database_path: str) -> None:
        self._database_path = database_path

    @staticmethod
    def validate_title(value: object) -> str:
        if not isinstance(value, str):
            raise TypeError("title must be text.")
        normalized = value.strip()
        if not normalized or len(normalized) > MAX_RESUME_TITLE_LENGTH:
            raise ValueError("title must contain 1–120 characters.")
        if any(ord(char) < 32 or 0xD800 <= ord(char) <= 0xDFFF for char in normalized):
            raise ValueError("title contains forbidden characters.")
        normalized.encode("utf-8", errors="strict")
        return normalized

    @staticmethod
    def validate_text(value: object) -> str:
        if not isinstance(value, str):
            raise TypeError("resume_text must be text.")
        normalized = value.replace("\r\n", "\n").replace("\r", "\n").strip()
        if not normalized or len(normalized) > MAX_RESUME_TEXT_LENGTH:
            raise ValueError("resume_text must contain 1–50000 characters.")
        if any(ord(char) < 32 and char not in "\n\t" for char in normalized):
            raise ValueError("resume_text contains forbidden control characters.")
        if any(0xD800 <= ord(char) <= 0xDFFF for char in normalized):
            raise ValueError("resume_text contains invalid Unicode.")
        normalized.encode("utf-8", errors="strict")
        return normalized

    @staticmethod
    def validate_version(value: object) -> int:
        if type(value) is not int or not 0 <= value <= MAX_RESUME_VERSION:
            raise ValueError("expected_version must be a non-negative SQLite integer.")
        return value

    def list(self, *, user_id: str) -> dict[str, Any]:
        if not self._database_path.startswith("file:") and not Path(self._database_path).exists():
            return {"schema_version": 1, "items": [], "truncated": False}
        database = SQLiteDatabase.open_read_only(self._database_path)
        try:
            try:
                rows = database.connection.execute(
                    "SELECT resume_id, title, version, created_at, updated_at "
                    "FROM candidate_resumes WHERE user_id = ? AND archived = 0 "
                    "ORDER BY updated_at DESC, resume_id DESC LIMIT ?",
                    (user_id, MAX_ACTIVE_RESUMES + 1),
                ).fetchall()
            except sqlite3.OperationalError as exc:
                if "no such table: candidate_resumes" in str(exc).casefold():
                    return {"schema_version": 1, "items": [], "truncated": False}
                raise
            truncated = len(rows) > MAX_ACTIVE_RESUMES
            items = [
                {"resume_id": str(row[0]), "title": str(row[1]), "version": int(row[2]),
                 "created_at": str(row[3]), "updated_at": str(row[4])}
                for row in rows[:MAX_ACTIVE_RESUMES]
            ]
            return {"schema_version": 1, "items": items, "truncated": truncated}
        finally:
            database.close()

    def get(self, *, user_id: str, resume_id: str) -> dict[str, Any]:
        self._validate_id(resume_id)
        if not self._database_path.startswith("file:") and not Path(self._database_path).exists():
            raise CandidateResumeNotFoundError()
        database = SQLiteDatabase.open_read_only(self._database_path)
        try:
            try:
                row = database.connection.execute(
                    "SELECT resume_id, title, resume_text, version, created_at, updated_at "
                    "FROM candidate_resumes WHERE user_id = ? AND resume_id = ? AND archived = 0",
                    (user_id, resume_id),
                ).fetchone()
            except sqlite3.OperationalError as exc:
                if "no such table: candidate_resumes" in str(exc).casefold():
                    raise CandidateResumeNotFoundError() from exc
                raise
            if row is None:
                raise CandidateResumeNotFoundError()
            return self._snapshot(row)
        finally:
            database.close()

    def create(self, *, user_id: str, title: object, resume_text: object) -> dict[str, Any]:
        clean_title = self.validate_title(title)
        clean_text = self.validate_text(resume_text)
        resume_id = uuid.uuid4().hex
        now = datetime.now(timezone.utc).isoformat()
        database = SQLiteDatabase(self._database_path, timeout=0)
        connection = database.connection
        try:
            connection.execute("BEGIN IMMEDIATE")
            self._ensure_schema(connection)
            count = connection.execute(
                "SELECT COUNT(*) FROM candidate_resumes WHERE user_id = ? AND archived = 0",
                (user_id,),
            ).fetchone()[0]
            if count >= MAX_ACTIVE_RESUMES:
                raise ValueError("candidate resume limit reached.")
            connection.execute(
                "INSERT INTO candidate_resumes "
                "(resume_id, user_id, title, resume_text, version, created_at, updated_at, archived) "
                "VALUES (?, ?, ?, ?, 1, ?, ?, 0)",
                (resume_id, user_id, clean_title, clean_text, now, now),
            )
            connection.commit()
            return {"schema_version": 1, "resume_id": resume_id, "title": clean_title,
                    "resume_text": clean_text, "version": 1, "created_at": now, "updated_at": now}
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            database.close()

    def update(
        self, *, user_id: str, resume_id: str, title: object,
        resume_text: object, expected_version: object,
    ) -> dict[str, Any]:
        self._validate_id(resume_id)
        clean_title = self.validate_title(title)
        clean_text = self.validate_text(resume_text)
        version = self.validate_version(expected_version)
        if version >= MAX_RESUME_VERSION:
            raise ValueError("resume version limit reached.")
        database = SQLiteDatabase(self._database_path, timeout=0)
        connection = database.connection
        try:
            connection.execute("BEGIN IMMEDIATE")
            self._ensure_schema(connection)
            row = connection.execute(
                "SELECT version, created_at FROM candidate_resumes "
                "WHERE user_id = ? AND resume_id = ? AND archived = 0",
                (user_id, resume_id),
            ).fetchone()
            if row is None:
                raise CandidateResumeNotFoundError()
            if int(row[0]) != version:
                raise CandidateResumeConflictError()
            now = datetime.now(timezone.utc).isoformat()
            cursor = connection.execute(
                "UPDATE candidate_resumes SET title = ?, resume_text = ?, version = ?, updated_at = ? "
                "WHERE user_id = ? AND resume_id = ? AND version = ? AND archived = 0",
                (clean_title, clean_text, version + 1, now, user_id, resume_id, version),
            )
            if cursor.rowcount != 1:
                raise CandidateResumeConflictError()
            connection.commit()
            return {"schema_version": 1, "resume_id": resume_id, "title": clean_title,
                    "resume_text": clean_text, "version": version + 1,
                    "created_at": str(row[1]), "updated_at": now}
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            database.close()

    def archive(self, *, user_id: str, resume_id: str, expected_version: object) -> None:
        self._validate_id(resume_id)
        version = self.validate_version(expected_version)
        if version >= MAX_RESUME_VERSION:
            raise ValueError("resume version limit reached.")
        database = SQLiteDatabase(self._database_path, timeout=0)
        connection = database.connection
        try:
            connection.execute("BEGIN IMMEDIATE")
            self._ensure_schema(connection)
            cursor = connection.execute(
                "UPDATE candidate_resumes SET archived = 1, version = version + 1, "
                "updated_at = ? WHERE user_id = ? AND resume_id = ? AND version = ? AND archived = 0",
                (datetime.now(timezone.utc).isoformat(), user_id, resume_id, version),
            )
            if cursor.rowcount != 1:
                exists = connection.execute(
                    "SELECT 1 FROM candidate_resumes WHERE user_id = ? AND resume_id = ? AND archived = 0",
                    (user_id, resume_id),
                ).fetchone()
                if exists is None:
                    raise CandidateResumeNotFoundError()
                raise CandidateResumeConflictError()
            connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            database.close()

    @staticmethod
    def _ensure_schema(connection: sqlite3.Connection) -> None:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS candidate_resumes ("
            "resume_id TEXT PRIMARY KEY NOT NULL, user_id TEXT NOT NULL, "
            "title TEXT NOT NULL, resume_text TEXT NOT NULL, version INTEGER NOT NULL CHECK(version >= 1), "
            "created_at TEXT NOT NULL, updated_at TEXT NOT NULL, archived INTEGER NOT NULL DEFAULT 0 "
            "CHECK(archived IN (0, 1)))"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_candidate_resumes_owner_updated "
            "ON candidate_resumes(user_id, archived, updated_at DESC, resume_id DESC)"
        )

    @staticmethod
    def _validate_id(value: object) -> str:
        if not isinstance(value, str) or len(value) != 32:
            raise ValueError("resume_id is invalid.")
        try:
            uuid.UUID(hex=value)
        except (ValueError, AttributeError) as exc:
            raise ValueError("resume_id is invalid.") from exc
        if value != value.lower():
            raise ValueError("resume_id is invalid.")
        return value

    @staticmethod
    def _snapshot(row: Any) -> dict[str, Any]:
        return {"schema_version": 1, "resume_id": str(row[0]), "title": str(row[1]),
                "resume_text": str(row[2]), "version": int(row[3]),
                "created_at": str(row[4]), "updated_at": str(row[5])}
