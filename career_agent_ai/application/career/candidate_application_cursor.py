"""Canonical owner-bound cursors for mutable candidate application collections."""

from __future__ import annotations

import base64
import binascii
import hashlib
import re


MAX_APPLICATION_CURSOR_LENGTH = 1200
MAX_SQLITE_INTEGER = (1 << 63) - 1
_CURSOR_REVISION = re.compile(r"[1-9][0-9]{0,18}\\Z")
_CURSOR_OWNER = re.compile(r"[0-9a-f]{16}\\Z")
_CURSOR_ID = re.compile(r"[A-Za-z0-9_-]+\\Z")


class InvalidCandidateApplicationCursorError(ValueError):
    """The supplied application cursor is malformed or belongs to another owner."""


class CandidateApplicationCursorStaleError(Exception):
    """The candidate application collection changed after this cursor was issued."""


def encode_candidate_application_cursor(
    owner_id: str, revision: int, application_id: str
) -> str:
    """Bind the last application ID to one owner and one collection revision."""
    owner = _identifier(owner_id, "owner_id")
    identifier = _identifier(application_id, "application_id")
    if type(revision) is not int or not 1 <= revision <= MAX_SQLITE_INTEGER:
        raise ValueError("Application collection revision is invalid.")
    encoded_id = base64.urlsafe_b64encode(identifier.encode("utf-8")).decode("ascii").rstrip("=")
    cursor = f"v1.{_owner_digest(owner)}.{revision}.{encoded_id}"
    if len(cursor) > MAX_APPLICATION_CURSOR_LENGTH:
        raise ValueError("Application cursor exceeds its published bound.")
    return cursor


def decode_candidate_application_cursor(
    cursor: str, owner_id: str
) -> tuple[int, str]:
    """Validate a cursor and return its pinned revision and exclusive application ID."""
    owner = _identifier(owner_id, "owner_id")
    if (
        not isinstance(cursor, str)
        or not cursor
        or len(cursor) > MAX_APPLICATION_CURSOR_LENGTH
        or cursor != cursor.strip()
    ):
        raise InvalidCandidateApplicationCursorError("Invalid application cursor.")
    parts = cursor.split(".", 3)
    if (
        len(parts) != 4
        or parts[0] != "v1"
        or not _CURSOR_OWNER.fullmatch(parts[1])
        or not _CURSOR_REVISION.fullmatch(parts[2])
        or not _CURSOR_ID.fullmatch(parts[3])
        or parts[1] != _owner_digest(owner)
    ):
        raise InvalidCandidateApplicationCursorError("Invalid application cursor.")
    revision = int(parts[2])
    if revision > MAX_SQLITE_INTEGER:
        raise InvalidCandidateApplicationCursorError("Invalid application cursor.")
    try:
        raw_id = base64.urlsafe_b64decode(parts[3] + "=" * (-len(parts[3]) % 4))
        if base64.urlsafe_b64encode(raw_id).decode("ascii").rstrip("=") != parts[3]:
            raise InvalidCandidateApplicationCursorError("Invalid application cursor.")
        application_id = raw_id.decode("utf-8", errors="strict")
        _identifier(application_id, "application_id")
    except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
        raise InvalidCandidateApplicationCursorError("Invalid application cursor.") from exc
    return revision, application_id


def _owner_digest(owner_id: str) -> str:
    return hashlib.sha256(owner_id.encode("utf-8")).hexdigest()[:16]


def _identifier(value: str, name: str) -> str:
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > 200
        or value != value.strip()
    ):
        raise ValueError(f"{name} must be a canonical non-empty string of at most 200 characters.")
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeEncodeError as exc:
        raise ValueError(f"{name} must contain only Unicode scalar values.") from exc
    return value
