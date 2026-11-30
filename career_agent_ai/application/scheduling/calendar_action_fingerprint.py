"""Stable, non-secret fingerprints for durable calendar actions."""

from __future__ import annotations

import json
from hashlib import sha256
from typing import Any, Mapping


def calendar_action_fingerprint(
    operation_id: str,
    action_type: str,
    payload: Mapping[str, Any],
) -> str:
    """Bind candidate confirmation to one durable operation and exact payload."""
    if not isinstance(operation_id, str) or not operation_id:
        raise ValueError("operation_id must be non-empty text.")
    if not isinstance(action_type, str) or not action_type:
        raise ValueError("action_type must be non-empty text.")
    if not isinstance(payload, Mapping):
        raise TypeError("payload must be a mapping.")
    try:
        encoded = json.dumps(
            {
                "operation_id": operation_id,
                "action_type": action_type,
                "payload": dict(payload),
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8", errors="strict")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise ValueError("Calendar action fingerprint input is not canonical JSON.") from exc
    return sha256(encoded).hexdigest()
