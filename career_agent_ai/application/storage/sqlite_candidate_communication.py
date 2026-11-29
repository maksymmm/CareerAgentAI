"""Owner-scoped candidate communication inbox and reply approval snapshots."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
import re
import sqlite3
from datetime import datetime, timezone
from typing import Any

from career_agent_ai.application.communication.models import (
    CommunicationMessage,
    MessageDirection,
    validate_identifier,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase


class CandidateCommunicationConflictError(RuntimeError):
    """Raised when an owner-bound message or reply preview changed concurrently."""


class SQLiteCandidateCommunicationStore:
    """Persist candidate ownership and version-bound reply preview approvals."""

    def __init__(self, database: SQLiteDatabase, *, initialize: bool = True) -> None:
        self._database = database
        if initialize:
            self._create_schema()

    def bind_message(self, user_id: str, message_id: str) -> None:
        """Bind one already-persisted message to exactly one candidate owner."""
        owner = validate_identifier(user_id, "user_id")
        identifier = validate_identifier(message_id, "message_id")
        self._begin_write()
        try:
            row = self._database.connection.execute(
                "SELECT direction FROM communication_messages WHERE message_id = ?",
                (identifier,),
            ).fetchone()
            if row is None:
                raise KeyError("Communication message does not exist.")
            existing = self._database.connection.execute(
                "SELECT user_id FROM candidate_communication_message_owners WHERE message_id = ?",
                (identifier,),
            ).fetchone()
            if existing is not None:
                if existing[0] != owner:
                    raise PermissionError("Communication message belongs to another candidate.")
                self._database.connection.commit()
                return
            self._database.connection.execute(
                "INSERT INTO candidate_communication_message_owners "
                "(message_id, user_id, created_at_epoch_us) VALUES (?, ?, ?)",
                (identifier, owner, self._now_epoch_microseconds()),
            )
            self._database.connection.commit()
        except Exception:
            if self._database.connection.in_transaction:
                self._database.connection.rollback()
            raise

    def get_owned_message(self, user_id: str, message_id: str) -> CommunicationMessage:
        """Load a message only after its trusted owner row matches the caller."""
        owner = validate_identifier(user_id, "user_id")
        identifier = validate_identifier(message_id, "message_id")
        binding = self._database.connection.execute(
            "SELECT user_id FROM candidate_communication_message_owners WHERE message_id = ?",
            (identifier,),
        ).fetchone()
        if binding is None or binding[0] != owner:
            raise KeyError("Unknown communication message for this candidate.")
        row = self._database.connection.execute(
            """SELECT message_id, thread_id, sender, recipient, subject, body,
                      direction, created_at, in_reply_to
               FROM communication_messages WHERE message_id = ?""",
            (identifier,),
        ).fetchone()
        if row is None:
            raise ValueError("Owned communication message is missing.")
        try:
            return CommunicationMessage(
                message_id=row[0],
                thread_id=row[1],
                sender=row[2],
                recipient=row[3],
                subject=row[4],
                body=row[5],
                direction=MessageDirection(row[6]),
                created_at=datetime.fromisoformat(row[7]),
                in_reply_to=row[8],
            )
        except (TypeError, ValueError) as exc:
            raise ValueError("Persisted candidate communication message is malformed.") from exc

    def list_messages(
        self, user_id: str, *, limit: int = 25, after: str | None = None
    ) -> dict[str, Any]:
        """Return a bounded owner-filtered keyset page without decoding foreign rows."""
        owner = validate_identifier(user_id, "user_id")
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("limit must be an integer from 1 through 100.")
        cursor = None
        if after is not None:
            cursor = validate_identifier(after, "after")
            if cursor != after:
                raise ValueError("after must be a canonical message identifier.")
        if cursor is None:
            rows = self._database.connection.execute(
                """SELECT message_id FROM candidate_communication_message_owners
                   WHERE user_id = ? ORDER BY message_id LIMIT ?""",
                (owner, limit + 1),
            ).fetchall()
        else:
            rows = self._database.connection.execute(
                """SELECT message_id FROM candidate_communication_message_owners
                   WHERE user_id = ? AND message_id > ?
                   ORDER BY message_id LIMIT ?""",
                (owner, cursor, limit + 1),
            ).fetchall()
        has_more = len(rows) > limit
        selected = rows[:limit]
        messages = [
            self._message_snapshot(self.get_owned_message(owner, row[0]))
            for row in selected
        ]
        return {
            "schema_version": 1,
            "items": messages,
            "next_cursor": selected[-1][0] if has_more and selected else None,
        }

    def create_reply_approval(
        self,
        user_id: str,
        reply_message_id: str,
        parent_message_id: str,
        parent_fingerprint: str,
        reply_fingerprint: str,
    ) -> dict[str, Any]:
        """Create an immutable version-one preview receipt or return an identical one."""
        owner = validate_identifier(user_id, "user_id")
        reply_id = validate_identifier(reply_message_id, "reply_message_id")
        parent_id = validate_identifier(parent_message_id, "parent_message_id")
        for value, field in (
            (parent_fingerprint, "parent_fingerprint"),
            (reply_fingerprint, "reply_fingerprint"),
        ):
            if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None:
                raise ValueError(f"{field} is malformed.")
        action_fingerprint = self._action_fingerprint(
            parent_fingerprint, reply_fingerprint
        )
        self._begin_write()
        try:
            existing = self._database.connection.execute(
                """SELECT user_id, parent_message_id, parent_fingerprint,
                          reply_fingerprint, action_fingerprint
                   FROM candidate_reply_approvals WHERE reply_message_id = ?""",
                (reply_id,),
            ).fetchone()
            if existing is not None:
                expected = (
                    owner, parent_id, parent_fingerprint, reply_fingerprint,
                    action_fingerprint,
                )
                if tuple(existing) != expected:
                    raise CandidateCommunicationConflictError(
                        "Reply ID is already bound to another candidate preview."
                    )
                result = self.get_reply_preview(owner, reply_id)
                self._database.connection.commit()
                return result
            now = self._now_epoch_microseconds()
            self._database.connection.execute(
                """INSERT INTO candidate_reply_approvals (
                       reply_message_id, user_id, parent_message_id,
                       parent_fingerprint, reply_fingerprint, action_fingerprint,
                       state_version, status, created_at_epoch_us, updated_at_epoch_us
                   ) VALUES (?, ?, ?, ?, ?, ?, 1, 'draft', ?, ?)""",
                (
                    reply_id, owner, parent_id, parent_fingerprint,
                    reply_fingerprint, action_fingerprint, now, now,
                ),
            )
            result = self.get_reply_preview(owner, reply_id)
            self._database.connection.commit()
            return result
        except Exception:
            if self._database.connection.in_transaction:
                self._database.connection.rollback()
            raise

    def get_reply_preview(self, user_id: str, reply_message_id: str) -> dict[str, Any]:
        """Return the exact owner-bound parent/reply snapshot and approval version."""
        owner = validate_identifier(user_id, "user_id")
        reply_id = validate_identifier(reply_message_id, "reply_message_id")
        row = self._database.connection.execute(
            """SELECT parent_message_id, parent_fingerprint, reply_fingerprint,
                      action_fingerprint, state_version, status
               FROM candidate_reply_approvals
               WHERE reply_message_id = ? AND user_id = ?""",
            (reply_id, owner),
        ).fetchone()
        if row is None:
            raise KeyError("Unknown reply draft for this candidate.")
        parent = self.get_owned_message(owner, row[0])
        reply = self.get_owned_message(owner, reply_id)
        parent_fingerprint = self._message_fingerprint(parent)
        draft_snapshot = reply if reply.direction == MessageDirection.DRAFT else replace(
            reply, direction=MessageDirection.DRAFT
        )
        reply_fingerprint = self._message_fingerprint(draft_snapshot)
        if (
            parent_fingerprint != row[1]
            or reply_fingerprint != row[2]
            or self._action_fingerprint(parent_fingerprint, reply_fingerprint) != row[3]
            or reply.direction not in {MessageDirection.DRAFT, MessageDirection.OUTBOUND}
            or (reply.direction == MessageDirection.OUTBOUND and row[5] != "approved")
            or reply.thread_id != parent.thread_id
            or reply.in_reply_to != parent.message_id
            or reply.sender != parent.recipient
            or reply.recipient != parent.sender
        ):
            raise CandidateCommunicationConflictError(
                "Reply preview no longer matches its persisted parent and draft."
            )
        return {
            "schema_version": 1,
            "reply_id": reply.message_id,
            "parent_message_id": parent.message_id,
            "thread_id": reply.thread_id,
            "state_version": row[4],
            "status": "sent" if reply.direction == MessageDirection.OUTBOUND else row[5],
            "action_fingerprint": row[3],
            "parent": self._message_snapshot(parent),
            "reply": self._message_snapshot(reply),
        }

    def approve_reply(
        self,
        user_id: str,
        reply_message_id: str,
        *,
        expected_state_version: int,
        action_fingerprint: str,
    ) -> dict[str, Any]:
        """Atomically approve only the exact current parent/draft snapshot."""
        if type(expected_state_version) is not int or not 1 <= expected_state_version <= (2**63 - 1):
            raise ValueError("state_version must be a positive SQLite integer.")
        if (
            not isinstance(action_fingerprint, str)
            or re.fullmatch(r"[0-9a-f]{64}", action_fingerprint) is None
        ):
            raise ValueError("action_fingerprint is malformed.")
        self._begin_write()
        try:
            current = self.get_reply_preview(user_id, reply_message_id)
            if (
                current["state_version"] != expected_state_version
                or current["action_fingerprint"] != action_fingerprint
            ):
                raise CandidateCommunicationConflictError(
                    "Reply approval does not match the current preview version."
                )
            if current["status"] == "approved":
                self._database.connection.commit()
                return current
            if current["status"] != "draft":
                raise CandidateCommunicationConflictError(
                    "Reply draft is not awaiting approval."
                )
            cursor = self._database.connection.execute(
                """UPDATE candidate_reply_approvals
                   SET status = 'approved', state_version = state_version + 1,
                       updated_at_epoch_us = ?
                   WHERE reply_message_id = ? AND user_id = ?
                     AND state_version = ? AND status = 'draft'
                     AND action_fingerprint = ?""",
                (
                    self._now_epoch_microseconds(), current["reply_id"],
                    validate_identifier(user_id, "user_id"), expected_state_version,
                    action_fingerprint,
                ),
            )
            if cursor.rowcount != 1:
                raise CandidateCommunicationConflictError(
                    "Reply approval lost a concurrent state-version race."
                )
            result = self.get_reply_preview(user_id, reply_message_id)
            self._database.connection.commit()
            return result
        except Exception:
            if self._database.connection.in_transaction:
                self._database.connection.rollback()
            raise

    def reset_reply_approval_for_reapproval(
        self,
        user_id: str,
        reply_message_id: str,
        *,
        expected_state_version: int,
        action_fingerprint: str,
    ) -> dict[str, Any]:
        """Invalidate a consumed approval only after the caller verifies no delivery."""
        if type(expected_state_version) is not int or not 1 <= expected_state_version <= (2**63 - 1):
            raise ValueError("state_version must be a positive SQLite integer.")
        if (
            not isinstance(action_fingerprint, str)
            or re.fullmatch(r"[0-9a-f]{64}", action_fingerprint) is None
        ):
            raise ValueError("action_fingerprint is malformed.")
        owner = validate_identifier(user_id, "user_id")
        reply_id = validate_identifier(reply_message_id, "reply_message_id")
        self._begin_write()
        try:
            current = self.get_reply_preview(owner, reply_id)
            if (
                current["status"] != "approved"
                or current["state_version"] != expected_state_version
                or current["action_fingerprint"] != action_fingerprint
            ):
                raise CandidateCommunicationConflictError(
                    "No-effect recovery does not match the current approved reply version."
                )
            cursor = self._database.connection.execute(
                """UPDATE candidate_reply_approvals
                   SET status = 'draft', state_version = state_version + 1,
                       updated_at_epoch_us = ?
                   WHERE reply_message_id = ? AND user_id = ?
                     AND state_version = ? AND status = 'approved'
                     AND action_fingerprint = ?""",
                (
                    self._now_epoch_microseconds(), reply_id, owner,
                    expected_state_version, action_fingerprint,
                ),
            )
            if cursor.rowcount != 1:
                raise CandidateCommunicationConflictError(
                    "No-effect recovery lost a concurrent approval-version race."
                )
            result = self.get_reply_preview(owner, reply_id)
            self._database.connection.commit()
            return result
        except Exception:
            if self._database.connection.in_transaction:
                self._database.connection.rollback()
            raise


    @staticmethod
    def _message_snapshot(message: CommunicationMessage) -> dict[str, Any]:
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

    @classmethod
    def _message_fingerprint(cls, message: CommunicationMessage) -> str:
        encoded = json.dumps(
            cls._message_snapshot(message),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    @staticmethod
    def _action_fingerprint(parent_fingerprint: str, reply_fingerprint: str) -> str:
        return hashlib.sha256(
            f"candidate-reply-v1:{parent_fingerprint}:{reply_fingerprint}".encode("ascii")
        ).hexdigest()

    @staticmethod
    def _now_epoch_microseconds() -> int:
        return int(datetime.now(timezone.utc).timestamp() * 1_000_000)

    def _begin_write(self) -> None:
        try:
            self._database.connection.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            raise CandidateCommunicationConflictError(
                "Candidate communication state is busy; no change was made."
            ) from exc

    def _create_schema(self) -> None:
        connection = self._database.connection
        connection.execute(
            """CREATE TABLE IF NOT EXISTS candidate_communication_message_owners (
                   message_id TEXT PRIMARY KEY,
                   user_id TEXT NOT NULL,
                   created_at_epoch_us INTEGER NOT NULL
               )"""
        )
        connection.execute(
            """CREATE INDEX IF NOT EXISTS idx_candidate_communication_owner_cursor
               ON candidate_communication_message_owners(user_id, message_id)"""
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS candidate_reply_approvals (
                   reply_message_id TEXT PRIMARY KEY,
                   user_id TEXT NOT NULL,
                   parent_message_id TEXT NOT NULL,
                   parent_fingerprint TEXT NOT NULL,
                   reply_fingerprint TEXT NOT NULL,
                   action_fingerprint TEXT NOT NULL,
                   state_version INTEGER NOT NULL CHECK(state_version >= 1),
                   status TEXT NOT NULL CHECK(status IN ('draft', 'approved')),
                   created_at_epoch_us INTEGER NOT NULL,
                   updated_at_epoch_us INTEGER NOT NULL
               )"""
        )
        connection.execute(
            """CREATE INDEX IF NOT EXISTS idx_candidate_reply_approvals_owner
               ON candidate_reply_approvals(user_id, reply_message_id)"""
        )
        connection.commit()
