from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Mapping

from .external_action_operation import ExternalActionOperation, ExternalActionStatus


class OperationConflictError(RuntimeError):
    """Raised when an operation cannot make the requested atomic transition."""


class ExternalActionOperationRepository(ABC):
    """Persistence boundary for crash-safe external-action operations."""

    @abstractmethod
    def create(self, operation: ExternalActionOperation) -> ExternalActionOperation:
        """Persist a new intent, or return its identical existing operation."""

    @abstractmethod
    def get(self, operation_id: str) -> ExternalActionOperation | None:
        """Return an operation by its stable identifier."""

    def find_reconciliation_required_for_event(
        self,
        event_id: str,
        source_state_version: int,
        action_type: str = "calendar.accept",
    ) -> tuple[ExternalActionOperation, ...]:
        """Find at most two ambiguous calendar operations for one event source version."""
        return ()

    @abstractmethod
    def transition(
        self,
        operation_id: str,
        expected_status: ExternalActionStatus,
        status: ExternalActionStatus,
        *,
        result: Mapping[str, Any] | None = None,
        error: str | None = None,
    ) -> ExternalActionOperation:
        """Atomically change an operation from the expected lifecycle state."""


    def replace_prepared_payload(
        self,
        operation_id: str,
        expected_payload: Mapping[str, Any],
        payload: Mapping[str, Any],
    ) -> ExternalActionOperation:
        """Atomically upgrade a prepared intent before any provider call."""
        raise NotImplementedError

    def replace_succeeded_result(
        self,
        operation_id: str,
        result: Mapping[str, Any],
    ) -> ExternalActionOperation:
        """Replace the result of a succeeded operation when reconciliation adds facts."""
        raise NotImplementedError
