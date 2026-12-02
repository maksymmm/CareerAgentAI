from __future__ import annotations

import math
import threading
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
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
    """Persist intent and coordinate approved adapter execution using fenced leases."""

    def __init__(
        self,
        repository: ExternalActionOperationRepository,
        adapter: ExternalActionAdapter,
        *,
        execution_allowed: Callable[[], bool] | None = None,
        execution_lease_seconds: float = 60.0,
        execution_max_duration_seconds: float = 900.0,
    ) -> None:
        if isinstance(execution_lease_seconds, bool) or not isinstance(
            execution_lease_seconds, (int, float)
        ):
            raise ValueError("execution_lease_seconds must be numeric.")
        if isinstance(execution_max_duration_seconds, bool) or not isinstance(
            execution_max_duration_seconds, (int, float)
        ):
            raise ValueError("execution_max_duration_seconds must be numeric.")
        try:
            lease_seconds = float(execution_lease_seconds)
        except (OverflowError, ValueError) as exc:
            raise ValueError("execution_lease_seconds must be finite.") from exc
        try:
            max_duration_seconds = float(execution_max_duration_seconds)
        except (OverflowError, ValueError) as exc:
            raise ValueError("execution_max_duration_seconds must be finite.") from exc
        if not math.isfinite(lease_seconds) or lease_seconds < 1.0:
            raise ValueError("execution_lease_seconds must be a finite number >= 1.")
        if (
            not math.isfinite(max_duration_seconds)
            or max_duration_seconds < lease_seconds
        ):
            raise ValueError(
                "execution_max_duration_seconds must be finite and >= execution_lease_seconds."
            )
        self._repository = repository
        self._adapter = adapter
        self._execution_allowed = execution_allowed
        self._execution_lease_seconds = lease_seconds
        self._execution_max_duration_seconds = max_duration_seconds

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

    def execute(
        self,
        operation_id: str,
        *,
        human_approved: bool,
    ) -> ExternalActionOperation:
        """Execute one approved action under a durable owner-scoped lease.

        Concurrent callers observe a live lease without stealing it. A restarted
        process may classify only an expired or legacy unleased operation as
        ambiguous. Every terminal write is fenced by owner, token and lease expiry.
        """
        operation = self._require_operation(operation_id)
        if operation.status in {
            ExternalActionStatus.SUCCEEDED,
            ExternalActionStatus.FAILED,
            ExternalActionStatus.RECONCILIATION_REQUIRED,
        }:
            return operation
        if operation.status == ExternalActionStatus.IN_PROGRESS:
            return self._repository.reconcile_expired_execution(
                operation.operation_id,
                datetime.now(timezone.utc),
                error="Execution lease expired or is missing; ambiguous outcome requires provider reconciliation.",
            )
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

        owner = uuid.uuid4().hex
        lease_expiry = datetime.now(timezone.utc) + timedelta(
            seconds=self._execution_lease_seconds
        )
        try:
            claimed = self._repository.claim_execution(
                operation.operation_id,
                owner,
                lease_expiry,
            )
        except OperationConflictError:
            current = self._require_operation(operation.operation_id)
            if current.status == ExternalActionStatus.IN_PROGRESS:
                return self._repository.reconcile_expired_execution(
                    operation.operation_id,
                    datetime.now(timezone.utc),
                    error="Another execution owns this operation; reconcile only after its lease expires.",
                )
            if current.status in {
                ExternalActionStatus.SUCCEEDED,
                ExternalActionStatus.FAILED,
                ExternalActionStatus.RECONCILIATION_REQUIRED,
            }:
                return current
            raise

        stop_heartbeat, heartbeat = self._start_lease_heartbeat(
            operation.operation_id,
            owner,
            claimed.execution_fence,
        )
        provider_result: Mapping[str, Any] | None = None
        provider_error: Exception | None = None
        failure_status: ExternalActionStatus | None = None
        try:
            provider_result = self._adapter.execute(
                claimed.operation_id,
                claimed.action_type,
                claimed.payload,
            )
        except AmbiguousExternalActionError as exc:
            provider_error = exc
            failure_status = ExternalActionStatus.RECONCILIATION_REQUIRED
        except Exception as exc:
            provider_error = exc
            failure_status = ExternalActionStatus.FAILED
        finally:
            stop_heartbeat.set()
            heartbeat.join(timeout=5.0)

        if provider_error is not None:
            assert failure_status is not None
            return self._persist_failure_outcome(
                claimed.operation_id,
                failure_status,
                provider_error,
                owner=owner,
                fencing_token=claimed.execution_fence,
            )

        try:
            return self._repository.finish_execution(
                claimed.operation_id,
                owner,
                claimed.execution_fence,
                ExternalActionStatus.SUCCEEDED,
                result=provider_result,
            )
        except Exception as persistence_error:
            current = self._repository.get(claimed.operation_id)
            if current is not None and current.status in {
                ExternalActionStatus.SUCCEEDED,
                ExternalActionStatus.RECONCILIATION_REQUIRED,
            }:
                return current
            if current is not None and current.status == ExternalActionStatus.IN_PROGRESS:
                try:
                    return self._repository.finish_execution(
                        claimed.operation_id,
                        owner,
                        claimed.execution_fence,
                        ExternalActionStatus.RECONCILIATION_REQUIRED,
                        error=(
                            "Provider returned success but the fenced durable write failed: "
                            f"{self._safe_error(persistence_error)}"
                        )[:1000],
                    )
                except Exception:
                    current = self._repository.get(claimed.operation_id)
                    if current is not None and current.status in {
                        ExternalActionStatus.SUCCEEDED,
                        ExternalActionStatus.RECONCILIATION_REQUIRED,
                    }:
                        return current
                    if current is not None and current.status == ExternalActionStatus.IN_PROGRESS:
                        return self._repository.reconcile_expired_execution(
                            claimed.operation_id,
                            datetime.now(timezone.utc),
                            error="Provider returned success but its execution lease could not be committed.",
                        )
            raise

    def _start_lease_heartbeat(
        self,
        operation_id: str,
        owner: str,
        fencing_token: int,
    ) -> tuple[threading.Event, threading.Thread]:
        """Renew a file-backed lease from a connection owned by the heartbeat thread."""
        stop = threading.Event()
        interval = max(0.1, self._execution_lease_seconds / 3.0)
        deadline = time.monotonic() + self._execution_max_duration_seconds

        def renew() -> None:
            while not stop.wait(interval):
                if time.monotonic() >= deadline:
                    return
                expiry = datetime.now(timezone.utc) + timedelta(
                    seconds=self._execution_lease_seconds
                )
                try:
                    renewed = self._repository.renew_execution_lease(
                        operation_id,
                        owner,
                        fencing_token,
                        expiry,
                    )
                except NotImplementedError:
                    return
                except Exception:
                    # A transient busy/IO error is retried. The durable expiry still
                    # bounds ownership if renewal remains unavailable.
                    continue
                if not renewed:
                    return

        thread = threading.Thread(
            target=renew,
            name=f"external-action-lease-{fencing_token}",
            daemon=True,
        )
        thread.start()
        return stop, thread

    def _persist_failure_outcome(
        self,
        operation_id: str,
        target_status: ExternalActionStatus,
        error: Exception,
        *,
        owner: str,
        fencing_token: int,
    ) -> ExternalActionOperation:
        """Persist a provider outcome only while this worker still owns its lease."""
        if target_status not in {
            ExternalActionStatus.FAILED,
            ExternalActionStatus.RECONCILIATION_REQUIRED,
        }:
            raise ValueError("target_status must represent a provider failure outcome.")
        safe_error = self._safe_error(error)
        try:
            return self._repository.finish_execution(
                operation_id,
                owner,
                fencing_token,
                target_status,
                error=safe_error,
            )
        except Exception as persistence_error:
            current = self._repository.get(operation_id)
            if current is not None and current.status in {
                target_status,
                ExternalActionStatus.RECONCILIATION_REQUIRED,
            }:
                return current
            if current is not None and current.status == ExternalActionStatus.IN_PROGRESS:
                try:
                    return self._repository.finish_execution(
                        operation_id,
                        owner,
                        fencing_token,
                        ExternalActionStatus.RECONCILIATION_REQUIRED,
                        error=(
                            "Provider failure outcome could not be durably classified: "
                            f"{self._safe_error(persistence_error)}"
                        )[:1000],
                    )
                except Exception:
                    current = self._repository.get(operation_id)
                    if current is not None and current.status in {
                        target_status,
                        ExternalActionStatus.RECONCILIATION_REQUIRED,
                    }:
                        return current
                    if current is not None and current.status == ExternalActionStatus.IN_PROGRESS:
                        return self._repository.reconcile_expired_execution(
                            operation_id,
                            datetime.now(timezone.utc),
                            error="Provider failure occurred after execution lease ownership was lost.",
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
