"""Durable single-use operator decisions for the no-I/O promotion executor."""

from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256

from career_agent_ai.application.external_actions import ExternalActionService, ExternalActionStatus
from career_agent_ai.application.external_actions.external_action_repository import (
    ExternalActionOperationRepository,
    OperationConflictError,
)
from career_agent_ai.application.release.promotion_approval import (
    PromotionApprovalDecision,
    PromotionApprovalSubmission,
    validate_promotion_approval_submission,
)
from career_agent_ai.application.release.promotion_execution import (
    DryRunPromotionAdapter,
    PromotionExecutionService,
    PromotionExecutionResult,
    validate_promotion_operation_id,
    validate_promotion_plan_payload,
)
from career_agent_ai.application.external_actions import ExternalActionOperation


class PromotionApprovalReceiptService:
    """Persist one immutable decision and consume approval once, without live I/O.

    Consumption is claimed durably before execution. A crash after the claim must
    be inspected, never retried automatically with the same approval.
    """

    def __init__(self, repository: ExternalActionOperationRepository) -> None:
        self._repository = repository
        self._executor = PromotionExecutionService(ExternalActionService(
            repository,
            PromotionExecutionService.action_adapter(DryRunPromotionAdapter()),
        ))

    def record(
        self,
        submission: PromotionApprovalSubmission,
        *,
        authenticated_operator_id: str,
        granted_scopes: tuple[str, ...],
    ) -> ExternalActionOperation:
        """Validate current intent and persist an immutable approve/decline receipt."""
        operation = self._repository.get(submission.operation_id)
        if operation is None:
            raise KeyError("Unknown promotion operation")
        existing = self._repository.get(self._receipt_id(submission.operation_id))
        if existing is None and operation.status != ExternalActionStatus.PREPARED:
            raise OperationConflictError("A completed operation cannot accept a new approval")
        decision = validate_promotion_approval_submission(
            self._approval_validation_view(operation) if existing else operation,
            authenticated_operator_id=authenticated_operator_id,
            granted_scopes=granted_scopes, submission=submission,
        )
        return self._repository.create(ExternalActionOperation(
            operation_id=self._receipt_id(submission.operation_id),
            action_type="release.approval.receipt.dry-run",
            payload={
                "schema_version": 1,
                "operation_id": submission.operation_id,
                "operator_id": submission.operator_id,
                "action_fingerprint": submission.action_fingerprint,
                "decision": decision.value,
            },
        ))

    def consume(
        self,
        operation_id: str,
        *,
        authenticated_operator_id: str,
        granted_scopes: tuple[str, ...],
    ) -> ExternalActionOperation:
        """Claim a matching approval once, then invoke only the fixed dry-run adapter."""
        receipt_id = self._receipt_id(operation_id)
        receipt = self._repository.get(receipt_id)
        if receipt is None or receipt.action_type != "release.approval.receipt.dry-run":
            raise PermissionError("A durable promotion approval is required")
        submission = PromotionApprovalSubmission.from_mapping(receipt.payload)
        operation = self._repository.get(operation_id)
        if operation is None or submission.operation_id != operation_id:
            raise ValueError("Approval does not match the promotion operation")
        decision = validate_promotion_approval_submission(
            self._approval_validation_view(operation), authenticated_operator_id=authenticated_operator_id,
            granted_scopes=granted_scopes, submission=submission,
        )
        if decision != PromotionApprovalDecision.APPROVE:
            raise PermissionError("Promotion was declined")
        plan = validate_promotion_plan_payload(operation.payload)
        if operation.status != ExternalActionStatus.PREPARED:
            raise OperationConflictError("Promotion operation is not awaiting execution")
        self._repository.transition(
            receipt_id, ExternalActionStatus.PREPARED, ExternalActionStatus.IN_PROGRESS,
        )
        result = self._executor.execute(operation_id, plan=plan, human_approved=True)
        if result is None:
            raise RuntimeError("Dry-run outcome requires inspection; approval is consumed")
        return self._repository.transition(
            receipt_id, ExternalActionStatus.IN_PROGRESS, ExternalActionStatus.SUCCEEDED,
            result=result.as_dict(),
        )

    @staticmethod
    def _approval_validation_view(operation: ExternalActionOperation) -> ExternalActionOperation:
        """Validate the immutable intent without carrying transient lifecycle ownership."""
        return replace(
            operation,
            status=ExternalActionStatus.PREPARED,
            result=None,
            error=None,
            execution_owner=None,
            execution_lease_expires_at=None,
        )

    @staticmethod
    def _receipt_id(operation_id: str) -> str:
        operation_id = validate_promotion_operation_id(operation_id)
        return "promotion-approval:" + sha256(operation_id.encode("ascii")).hexdigest()

    def recover_claim(
        self,
        operation_id: str,
        *,
        authenticated_operator_id: str,
        granted_scopes: tuple[str, ...],
    ) -> ExternalActionOperation:
        """Classify an interrupted execution for reconciliation without adapter I/O.

        This is an explicit operator recovery action, not automatic consumption or
        permission to reuse the approval. Repeated recovery remains idempotent.
        """
        receipt_id = self._receipt_id(operation_id)
        receipt = self._repository.get(receipt_id)
        operation = self._repository.get(operation_id)
        if receipt is None or receipt.action_type != "release.approval.receipt.dry-run":
            raise PermissionError("A durable promotion approval is required")
        submission = PromotionApprovalSubmission.from_mapping(receipt.payload)
        if operation is None or submission.operation_id != operation_id:
            raise ValueError("Approval does not match the promotion operation")
        decision = validate_promotion_approval_submission(
            self._approval_validation_view(operation),
            authenticated_operator_id=authenticated_operator_id,
            granted_scopes=granted_scopes, submission=submission,
        )
        if decision != PromotionApprovalDecision.APPROVE:
            raise PermissionError("Promotion was declined")
        recoverable = {ExternalActionStatus.IN_PROGRESS, ExternalActionStatus.RECONCILIATION_REQUIRED}
        if operation.status == ExternalActionStatus.IN_PROGRESS:
            operation = self._repository.reconcile_expired_execution(
                operation_id,
                datetime.now(timezone.utc),
                error="Interrupted promotion execution requires independent reconciliation",
            )
            if operation.status == ExternalActionStatus.IN_PROGRESS:
                raise OperationConflictError("Promotion execution lease is still active")
        if operation.status == ExternalActionStatus.SUCCEEDED:
            plan = validate_promotion_plan_payload(operation.payload)
            if operation.result is None:
                raise ValueError("Successful promotion has no durable result")
            if set(operation.result) != {
                "execution_id", "execution_mode", "target_reference", "rollback_reference",
            }:
                raise ValueError("Successful promotion result fields do not match schema")
            result = PromotionExecutionResult(**dict(operation.result))
            plan.verify_target_reference(result.target_reference)
            plan.verify_rollback_reference(result.rollback_reference)
            if receipt.status == ExternalActionStatus.SUCCEEDED:
                if dict(receipt.result or {}) != result.as_dict():
                    raise ValueError("Receipt result does not match durable execution")
                return receipt
            if receipt.status not in recoverable:
                raise OperationConflictError("Only a consumed approval can be completed")
            return self._repository.transition(
                receipt_id, receipt.status, ExternalActionStatus.SUCCEEDED,
                result=result.as_dict(),
            )
        if operation.status == ExternalActionStatus.PREPARED and receipt.status in recoverable:
            if receipt.status == ExternalActionStatus.RECONCILIATION_REQUIRED:
                return receipt
            return self._repository.transition(
                receipt_id, ExternalActionStatus.IN_PROGRESS,
                ExternalActionStatus.RECONCILIATION_REQUIRED,
                error="Approval consumed before execution; inspect before any further action",
            )
        if receipt.status not in recoverable or operation.status not in recoverable:
            raise OperationConflictError("Only an interrupted promotion execution can be recovered")
        if receipt.status == ExternalActionStatus.RECONCILIATION_REQUIRED:
            return receipt
        return self._repository.transition(
            receipt_id, ExternalActionStatus.IN_PROGRESS,
            ExternalActionStatus.RECONCILIATION_REQUIRED,
            error="Approval consumed; interrupted execution must not be retried",
        )
