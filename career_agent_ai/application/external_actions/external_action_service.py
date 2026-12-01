from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any, Mapping, Protocol

from career_agent_ai.application.observability.structured_logging import redact_text

from .external_action_operation import ExternalActionOperation, ExternalActionStatus
from .external_action_repository import (
    ExternalActionOperationRepository,
    OperationConflictError,
)


class AmbiguousExternalActionError(RuntimeError):
    """Raised after a provider may have completed an action without a durable outcome."""


class ExternalActionAdapter(Protocol):
    """Provider-neutral boundary for a consequential external action."""

    def execute(
        self,
        operation_id: str,
        action_type: str,
        payload: Mapping[str, Any],
    ) -> Mapping[str, Any]:
        """Execute once using operation_id as the provider idempotency key."""


class ExternalActionService:
    """Persist intent and coordinate approved adapter execution without blind retry."""

    def __init__(
        self,
        repository: ExternalActionOperationRepository,
        adapter: ExternalActionAdapter,
        *,
        execution_allowed: Callable[[], bool] | None = None,
    ) -> None:
        self._repository = repository
        self._adapter = adapter
        self._execution_allowed = execution_allowed

    def prepare(
        self,
        operation_id: str,
        action_type: str,
        payload: Mapping[str, Any],
    ) -> ExternalActionOperation:
        """Durably record an external-action intent before any provider call."""
        return self._repository.create(
            ExternalActionOperation(
                operation_id=operation_id,
                action_type=action_type,
                payload=payload,
            )
        )

    def get(self, operation_id: str) -> ExternalActionOperation | None:
        """Return an existing operation without changing its durable state."""
        return self._repository.get(operation_id)

    def find_reconciliation_required_for_event(
        self,
        event_id: str,
        source_state_version: int,
        action_type: str = "calendar.accept",
    ) -> tuple[ExternalActionOperation, ...]:
        """Find bounded pointerless calendar candidates without exposing operation IDs."""
        return self._repository.find_reconciliation_required_for_event(
            event_id, source_state_version, action_type
        )

    def execute(
        self,
        operation_id: str,
        *,
        human_approved: bool,
        stale_after_seconds: int = 300,
        now: datetime | None = None,
    ) -> ExternalActionOperation:
        """Execute once while protecting live provider calls and concurrent claims.

        A live ``in_progress`` operation is left unchanged during its bounded grace
        period. Only older operations are promoted to reconciliation, and recovery
        never invokes the adapter. When callers race to claim ``prepared``, only
        the compare-and-swap winner may invoke the adapter; losers return the same
        durable operation only when its immutable identity and payload still match.
        """
        if (
            type(stale_after_seconds) is not int
            or not 1 <= stale_after_seconds <= 3600
        ):
            raise ValueError("stale_after_seconds must be an integer from 1 to 3600.")
        current_time = now if now is not None else datetime.now(timezone.utc)
        if (
            not isinstance(current_time, datetime)
            or current_time.tzinfo is None
            or current_time.utcoffset() is None
        ):
            raise ValueError("now must be a timezone-aware datetime.")

        operation = self._require_operation(operation_id)
        if operation.status in {
            ExternalActionStatus.SUCCEEDED,
            ExternalActionStatus.FAILED,
            ExternalActionStatus.RECONCILIATION_REQUIRED,
        }:
            return operation
        if operation.status == ExternalActionStatus.IN_PROGRESS:
            age = (
                current_time.astimezone(timezone.utc)
                - operation.updated_at.astimezone(timezone.utc)
            ).total_seconds()
            if age < stale_after_seconds:
                return operation
            try:
                return self._repository.transition(
                    operation.operation_id,
                    ExternalActionStatus.IN_PROGRESS,
                    ExternalActionStatus.RECONCILIATION_REQUIRED,
                    error="Previous execution has an ambiguous outcome; reconcile with the provider.",
                )
            except OperationConflictError:
                current = self._repository.get(operation.operation_id)
                if current is None:
                    raise
                if current.status != ExternalActionStatus.IN_PROGRESS:
                    return current
                raise
        if not isinstance(human_approved, bool):
            raise TypeError("human_approved must be a boolean.")
        if human_approved is not True:
            raise PermissionError("Explicit human approval is required before execution.")
        if self._execution_allowed is not None:
            execution_allowed = self._execution_allowed()
            if not isinstance(execution_allowed, bool):
                raise TypeError("execution_allowed callback must return a boolean.")
            if execution_allowed is not True:
                raise PermissionError(
                    "Consequential external actions are disabled by runtime policy."
                )

        try:
            operation = self._repository.transition(
                operation.operation_id,
                ExternalActionStatus.PREPARED,
                ExternalActionStatus.IN_PROGRESS,
            )
        except OperationConflictError:
            current = self._repository.get(operation.operation_id)
            if (
                current is None
                or current.operation_id != operation.operation_id
                or current.action_type != operation.action_type
                or dict(current.payload) != dict(operation.payload)
                or current.status == ExternalActionStatus.PREPARED
            ):
                raise
            return current
        try:
            result = self._adapter.execute(
                operation.operation_id,
                operation.action_type,
                operation.payload,
            )
        except AmbiguousExternalActionError as exc:
            return self._persist_failure_outcome(
                operation.operation_id,
                ExternalActionStatus.RECONCILIATION_REQUIRED,
                exc,
            )
        except Exception as exc:
            return self._persist_failure_outcome(
                operation.operation_id,
                ExternalActionStatus.FAILED,
                exc,
            )
        try:
            return self._repository.transition(
                operation.operation_id,
                ExternalActionStatus.IN_PROGRESS,
                ExternalActionStatus.SUCCEEDED,
                result=result,
            )
        except Exception as persistence_error:
            # The provider has already returned success. If the terminal write did
            # not become durable, never classify the action as safely retryable.
            current = self._repository.get(operation.operation_id)
            if current is not None and current.status == ExternalActionStatus.SUCCEEDED:
                return current
            if current is not None and current.status == ExternalActionStatus.RECONCILIATION_REQUIRED:
                return current
            if current is not None and current.status == ExternalActionStatus.IN_PROGRESS:
                try:
                    return self._repository.transition(
                        operation.operation_id,
                        ExternalActionStatus.IN_PROGRESS,
                        ExternalActionStatus.RECONCILIATION_REQUIRED,
                        error=(
                            "Provider returned success but the durable success write "
                            f"failed: {self._safe_error(persistence_error)}"
                        )[:1000],
                    )
                except Exception:
                    pass
            raise

    def _persist_failure_outcome(
        self,
        operation_id: str,
        target_status: ExternalActionStatus,
        error: Exception,
    ) -> ExternalActionOperation:
        """Persist a provider failure without stranding an in-progress action.

        If the intended terminal write fails, the action is conservatively moved to
        reconciliation_required. This prevents a transient local persistence failure
        from making an externally ambiguous action look safely retryable or terminal.
        """
        if target_status not in {
            ExternalActionStatus.FAILED,
            ExternalActionStatus.RECONCILIATION_REQUIRED,
        }:
            raise ValueError("target_status must represent a provider failure outcome.")
        safe_error = self._safe_error(error)
        try:
            return self._repository.transition(
                operation_id,
                ExternalActionStatus.IN_PROGRESS,
                target_status,
                error=safe_error,
            )
        except Exception as persistence_error:
            current = self._repository.get(operation_id)
            if current is not None and current.status == target_status:
                return current
            if (
                current is not None
                and current.status == ExternalActionStatus.RECONCILIATION_REQUIRED
            ):
                return current
            if current is not None and current.status == ExternalActionStatus.IN_PROGRESS:
                return self._repository.transition(
                    operation_id,
                    ExternalActionStatus.IN_PROGRESS,
                    ExternalActionStatus.RECONCILIATION_REQUIRED,
                    error=(
                        "Provider failure outcome could not be durably classified: "
                        f"{self._safe_error(persistence_error)}"
                    )[:1000],
                )
            raise

    def replace_prepared_payload(
        self,
        operation_id: str,
        expected_payload: Mapping[str, Any],
        payload: Mapping[str, Any],
    ) -> ExternalActionOperation:
        """Upgrade a prepared durable intent before it can reach the provider."""
        return self._repository.replace_prepared_payload(
            operation_id, expected_payload, payload
        )

    def replace_succeeded_result(
        self,
        operation_id: str,
        result: Mapping[str, Any],
    ) -> ExternalActionOperation:
        """Replace the durable result of an already-succeeded operation."""
        return self._repository.replace_succeeded_result(operation_id, result)

    def reopen_failed(self, operation_id: str) -> ExternalActionOperation:
        """Reopen a definite no-effect failure for a deliberate retry.

        Callers must use this only when their adapter contract guarantees that a
        FAILED outcome means no external side effect occurred.
        """
        operation = self._require_operation(operation_id)
        if operation.status == ExternalActionStatus.PREPARED:
            return operation
        if operation.status != ExternalActionStatus.FAILED:
            raise ValueError("Only a failed operation can be reopened for retry.")
        return self._repository.transition(
            operation.operation_id,
            ExternalActionStatus.FAILED,
            ExternalActionStatus.PREPARED,
        )

    def resolve_reconciliation(
        self,
        operation_id: str,
        *,
        confirmed_succeeded: bool,
        result: Mapping[str, Any] | None = None,
    ) -> ExternalActionOperation:
        """Resolve an ambiguous provider outcome after explicit external verification.

        A confirmed success becomes terminal succeeded with a durable result.
        A confirmed no-effect outcome returns to prepared so the same stable
        idempotency key can be deliberately retried without creating a new intent.
        """
        if not isinstance(confirmed_succeeded, bool):
            raise TypeError("confirmed_succeeded must be a boolean.")
        operation = self._require_operation(operation_id)
        if operation.status != ExternalActionStatus.RECONCILIATION_REQUIRED:
            raise ValueError("Operation is not awaiting reconciliation.")
        if confirmed_succeeded:
            if result is None:
                raise ValueError("Confirmed success requires a durable result.")
            return self._repository.transition(
                operation.operation_id,
                ExternalActionStatus.RECONCILIATION_REQUIRED,
                ExternalActionStatus.SUCCEEDED,
                result=result,
            )
        if result is not None:
            raise ValueError("Confirmed no-effect reconciliation must not include a result.")
        return self._repository.transition(
            operation.operation_id,
            ExternalActionStatus.RECONCILIATION_REQUIRED,
            ExternalActionStatus.PREPARED,
        )

    def _require_operation(self, operation_id: str) -> ExternalActionOperation:
        operation = self._repository.get(operation_id)
        if operation is None:
            raise KeyError(f"Unknown external-action operation: {operation_id!r}")
        return operation

    @staticmethod
    def _safe_error(error: Exception) -> str:
        message = str(error).strip()
        if not message:
            message = type(error).__name__
        return redact_text(message)[:1000]
