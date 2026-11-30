"""Stable identity for candidate-approved employer withdrawal operations."""
from __future__ import annotations

from hashlib import sha256


def candidate_employer_withdrawal_operation_id(user_id: str, application_id: str) -> str:
    """Derive the non-PII idempotency key from already validated canonical identifiers."""
    digest = sha256(f"{user_id}\0{application_id}".encode("utf-8")).hexdigest()
    return f"candidate-application-withdrawal:{digest}"
