"""Persistence boundary for communication continuation state."""

from __future__ import annotations

from typing import Protocol

from .models import CommunicationMessage


class CommunicationRepository(Protocol):
    """Store and retrieve validated messages and provider identifiers."""

    def save(self, message: CommunicationMessage) -> CommunicationMessage:
        """Persist a message idempotently or reject conflicting reuse."""

    def get(self, message_id: str) -> CommunicationMessage | None:
        """Return one persisted message."""

    def update_draft(
        self,
        expected: CommunicationMessage,
        replacement: CommunicationMessage,
    ) -> CommunicationMessage:
        """Compare-and-swap an unsent draft without changing its provider identity."""

    def list_thread(self, thread_id: str) -> tuple[CommunicationMessage, ...]:
        """Return a thread in chronological order."""

    def claim_delivery(self, message_id: str, operation_id: str) -> None:
        """Atomically bind an unsent draft to its sole delivery operation."""

    def release_delivery(self, message_id: str, operation_id: str) -> None:
        """Release a claim only after a definite failure before delivery."""

    def restore_delivery_for_retry(self, message_id: str, operation_id: str) -> None:
        """Restore the exact claimed message to draft after verified no delivery."""
