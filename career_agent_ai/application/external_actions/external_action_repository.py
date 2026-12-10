from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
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

    def claim_execution(
        self,
        operation_id: str,
        owner: str,
        lease_expires_at: datetime,
    ) -> ExternalActionOperation:
        """Atomically claim a prepared operation and allocate a fencing token."""
        raise NotImplementedError

    def renew_execution_lease(
        self,
        operation_id: str,
        owner: str,
        fencing_token: int,
        lease_expires_at: datetime,
    ) -> bool:
        """Extend a still-live lease owned by the exact worker and fencing token."""
        raise NotImplementedError

    def finish_execution(
        self,
        operation_id: str,
        owner: str,
        fencing_token: int,
        status: ExternalActionStatus,
        *,
        result: Mapping[str, Any] | None = None,
        error: str | None = None,
    ) -> ExternalActionOperation:
        """Persist an outcome only while the caller owns an unexpired lease."""
        raise NotImplementedError

    def reconcile_expired_execution(
        self,
        operation_id: str,
        now: datetime,
        *,
        error: str,
    ) -> ExternalActionOperation:
        """Classify only an expired or legacy unleased execution as ambiguous."""
        raise NotImplementedError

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
