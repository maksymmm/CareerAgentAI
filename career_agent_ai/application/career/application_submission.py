"""Crash-safe provider boundary for job application submission."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from hashlib import sha256
from typing import Any, Mapping, Protocol

from career_agent_ai.application.external_actions import (
    AmbiguousExternalActionError,
    ExternalActionOperation,
    ExternalActionService,
    ExternalActionStatus,
)


def _validated_artifact(content: Any, digest: Any) -> tuple[str, str]:
    """Validate an immutable approved artifact and its SHA-256 digest."""
    if not isinstance(content, str):
        raise TypeError("artifact_content must be text.")
    normalized = content.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized or len(normalized) > 100_000:
        raise ValueError("artifact_content must contain 1 to 100000 characters.")
    if any(ord(ch) < 32 and ch not in "\n\t" for ch in normalized):
        raise ValueError("artifact_content contains forbidden control characters.")
    if any(0xD800 <= ord(ch) <= 0xDFFF for ch in normalized):
        raise ValueError("artifact_content contains a forbidden Unicode surrogate.")
    if not isinstance(digest, str):
        raise TypeError("artifact_sha256 must be text.")
    normalized_digest = digest.strip().lower()
    if (
        len(normalized_digest) != 64
        or any(ch not in "0123456789abcdef" for ch in normalized_digest)
        or sha256(normalized.encode("utf-8")).hexdigest() != normalized_digest
    ):
        raise ValueError("artifact_sha256 does not match artifact_content.")
    return normalized, normalized_digest


def _validated_sha256(value: Any, field: str) -> str:
    """Validate a normalized SHA-256 digest used to bind durable intent."""
    if not isinstance(value, str):
        raise TypeError(f"{field} must be text.")
    normalized = value.strip().lower()
    if len(normalized) != 64 or any(ch not in "0123456789abcdef" for ch in normalized):
        raise ValueError(f"{field} must be a lowercase SHA-256 digest.")
    return normalized


def _provider_result_identifier(
    value: Any, field: str, *, maximum: int = 200
) -> str:
    """Validate a provider-returned identifier before durable serialization."""
    if not isinstance(value, str):
        raise ValueError(f"Provider {field} must be text.")
    normalized = value.strip()
    if not normalized or len(normalized) > maximum:
        raise ValueError(f"Provider {field} is malformed.")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in normalized):
        raise ValueError(f"Provider {field} contains forbidden control characters.")
    if any(0xD800 <= ord(ch) <= 0xDFFF for ch in normalized):
        raise ValueError(f"Provider {field} contains a forbidden Unicode surrogate.")
    return normalized


class PreSubmissionError(RuntimeError):
    """Signal that submission failed before any external effect was attempted."""


class ReconciliationEvidenceError(RuntimeError):
    """Provider evidence is missing, inconclusive, or contradicts a claimed outcome."""


class EvidenceState(str, Enum):
    """What a provider lookup can conclude about one idempotency key.

    ``ABSENT_CONFIRMED`` is evidence of absence and may only be reported by a provider
    whose lookup is authoritative for that key (the sandbox ledger commits an effect
    atomically with its record). A lookup that merely finds nothing, is eventually
    consistent, or failed must report ``UNKNOWN``: absence of a record is then not
    evidence that no external effect occurred.
    """

    PRESENT = "present"
    ABSENT_CONFIRMED = "absent_confirmed"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class SubmissionEvidence:
    """Provider-side evidence for one submission idempotency key."""

    state: EvidenceState
    job_id: str | None = None
    application_id: str | None = None
    provider_submission_id: str | None = None
    artifact_sha256: str | None = None
    candidate_snapshot_sha256: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.state, EvidenceState):
            raise TypeError("state must be an EvidenceState.")
        fields = (
            self.job_id,
            self.application_id,
            self.provider_submission_id,
            self.artifact_sha256,
            self.candidate_snapshot_sha256,
        )
        if self.state == EvidenceState.PRESENT:
            if any(not isinstance(value, str) or not value for value in fields):
                raise ValueError("Present evidence must carry every identity field.")
        elif any(value is not None for value in fields):
            raise ValueError("Absent or unknown evidence must not carry identity fields.")


class VerifiableSubmissionProvider(Protocol):
    """Optional provider capability: look up durable evidence by idempotency key."""

    def verify_submission(self, operation_id: str) -> SubmissionEvidence:
        """Return evidence for operation_id without causing any provider effect."""


class ApplicationSubmissionAdapter(Protocol):
    """Provider-neutral boundary for one consequential job application submission."""

    @property
    def is_dry_run(self) -> bool:
        """Return whether the adapter is guaranteed to avoid external side effects."""

    def submit(
        self,
        operation_id: str,
        job_id: str,
        application_id: str,
        artifact_content: str,
        artifact_sha256: str,
        candidate_snapshot_sha256: str,
    ) -> Mapping[str, Any]:
        """Submit one artifact bound to the approved candidate snapshot."""


class _SubmissionActionAdapter:
    def __init__(self, provider: ApplicationSubmissionAdapter) -> None:
        self._provider = provider

    def execute(
        self, operation_id: str, action_type: str, payload: Mapping[str, Any]
    ) -> Mapping[str, Any]:
        if action_type != "application.submit":
            raise ValueError("Unsupported application submission action type.")
        job_id = str(payload["job_id"]).strip()
        application_id = str(payload["application_id"]).strip()
        artifact_content, artifact_digest = _validated_artifact(
            payload.get("artifact_content"),
            payload.get("artifact_sha256"),
        )
        candidate_snapshot_digest = _validated_sha256(
            payload.get("candidate_snapshot_sha256"),
            "candidate_snapshot_sha256",
        )
        if not job_id or not application_id:
            raise ValueError("Prepared application submission identifiers are malformed.")
        try:
            result = self._provider.submit(
                operation_id,
                job_id,
                application_id,
                artifact_content,
                artifact_digest,
                candidate_snapshot_digest,
            )
        except PreSubmissionError:
            raise
        except Exception as exc:
            raise AmbiguousExternalActionError(
                "Application provider outcome is uncertain and requires reconciliation."
            ) from exc
        if not isinstance(result, Mapping):
            raise AmbiguousExternalActionError(
                "Application provider returned malformed submission data."
            )
        try:
            returned_application = _provider_result_identifier(
                result.get("application_id"), "application_id"
            )
            returned_job = _provider_result_identifier(result.get("job_id"), "job_id")
            returned_digest = _validated_sha256(
                result.get("artifact_sha256"), "artifact_sha256"
            )
            returned_candidate_snapshot = _validated_sha256(
                result.get("candidate_snapshot_sha256"),
                "candidate_snapshot_sha256",
            )
            provider_submission_id = _provider_result_identifier(
                result.get("provider_submission_id"),
                "provider_submission_id",
                maximum=1_000,
            )
        except (TypeError, ValueError) as exc:
            raise AmbiguousExternalActionError(
                "Application provider returned malformed submission data."
            ) from exc
        if (
            returned_application != application_id
            or returned_job != job_id
            or returned_digest != artifact_digest
            or returned_candidate_snapshot != candidate_snapshot_digest
        ):
            raise AmbiguousExternalActionError(
                "Application provider result does not match the prepared intent."
            )
        # Persist only the validated, JSON-safe contract. Provider-specific extras
        # may contain arbitrary objects and are deliberately excluded.
        return {
            "job_id": returned_job,
            "application_id": returned_application,
            "provider_submission_id": provider_submission_id,
            "artifact_sha256": returned_digest,
            "candidate_snapshot_sha256": returned_candidate_snapshot,
        }


class ApplicationSubmissionService:
    """Prepare and execute human-approved, idempotent application submissions."""

    def __init__(
        self,
        provider: ApplicationSubmissionAdapter,
        external_actions: ExternalActionService,
        *,
        require_provider_evidence: bool = False,
    ) -> None:
        """Bind a provider; optionally require provider evidence for reconciliation.

        With ``require_provider_evidence`` an ambiguous outcome can be resolved only
        against the provider's own evidence, never on an operator's claim alone.
        """
        if not isinstance(require_provider_evidence, bool):
            raise TypeError("require_provider_evidence must be a boolean.")
        verifier = getattr(provider, "verify_submission", None)
        if require_provider_evidence and not callable(verifier):
            raise TypeError("Provider must implement verify_submission for evidence checks.")
        self._provider = provider
        self._external_actions = external_actions
        self._verifier = verifier if require_provider_evidence else None

    @staticmethod
    def action_adapter(provider: ApplicationSubmissionAdapter) -> _SubmissionActionAdapter:
        """Build the external-action bridge for application submissions."""
        return _SubmissionActionAdapter(provider)

    def get_operation(self, operation_id: str) -> ExternalActionOperation | None:
        """Return durable submission-operation state without executing a provider call."""
        operation_id = self._identifier(operation_id, "operation_id")
        return self._external_actions.get(operation_id)

    def submit(
        self,
        operation_id: str,
        *,
        job_id: str,
        application_id: str,
        artifact_content: str,
        artifact_sha256: str,
        candidate_snapshot_sha256: str,
        human_approved: bool,
    ) -> Mapping[str, Any] | None:
        """Submit one exact approved application artifact after explicit human approval."""
        if not isinstance(human_approved, bool):
            raise TypeError("human_approved must be a boolean.")
        operation_id = self._identifier(operation_id, "operation_id")
        job_id = self._identifier(job_id, "job_id")
        application_id = self._identifier(application_id, "application_id")
        artifact_content, artifact_sha256 = _validated_artifact(
            artifact_content, artifact_sha256
        )
        candidate_snapshot_sha256 = _validated_sha256(
            candidate_snapshot_sha256, "candidate_snapshot_sha256"
        )
        payload = {
            "job_id": job_id,
            "application_id": application_id,
            "artifact_content": artifact_content,
            "artifact_sha256": artifact_sha256,
            "candidate_snapshot_sha256": candidate_snapshot_sha256,
        }
        existing = self._external_actions.get(operation_id)
        legacy_payload = dict(payload)
        del legacy_payload["candidate_snapshot_sha256"]
        legacy_intent = False
        if existing is not None:
            if existing.action_type != "application.submit":
                raise ValueError("operation_id is already bound to another submission intent.")
            existing_payload = dict(existing.payload)
            legacy_intent = existing_payload == legacy_payload
            if existing_payload != payload and not legacy_intent:
                raise ValueError("operation_id is already bound to another submission intent.")
            if legacy_intent and existing.status == ExternalActionStatus.SUCCEEDED:
                return self._validated_legacy_result(existing, legacy_payload)
            if existing.status == ExternalActionStatus.FAILED and human_approved:
                # Submission adapters only expose FAILED for outcomes that are known
                # to have produced no provider-side effect, so the same stable
                # idempotency key can be deliberately retried after approval.
                existing = self._external_actions.reopen_failed(operation_id)
            if legacy_intent and existing.status == ExternalActionStatus.PREPARED:
                # A prepared operation has never reached the provider, so it is safe
                # to bind the current approved snapshot using an atomic CAS update.
                existing = self._external_actions.replace_prepared_payload(
                    operation_id, legacy_payload, payload
                )
                legacy_intent = False
        else:
            self._external_actions.prepare(operation_id, "application.submit", payload)
        operation = self._external_actions.execute(
            operation_id, human_approved=human_approved
        )
        if operation.status != ExternalActionStatus.SUCCEEDED:
            return None
        return self._validated_result(
            operation,
            payload,
            candidate_snapshot_sha256=candidate_snapshot_sha256,
        )

    @staticmethod
    def _validated_result(
        operation: ExternalActionOperation,
        payload: Mapping[str, Any],
        *,
        candidate_snapshot_sha256: str | None,
        strict_schema: bool = True,
    ) -> Mapping[str, Any]:
        """Validate durable success evidence against its immutable intent."""
        if operation.result is None:
            raise ValueError("Successful application submission has no durable result.")
        result = dict(operation.result)
        expected_keys = {
            "job_id",
            "application_id",
            "provider_submission_id",
            "artifact_sha256",
        }
        if candidate_snapshot_sha256 is not None:
            expected_keys.add("candidate_snapshot_sha256")
        result_keys = set(result)
        if (
            (strict_schema and result_keys != expected_keys)
            or (not strict_schema and not expected_keys.issubset(result_keys))
        ):
            raise ValueError("Durable submission result has an invalid schema.")
        artifact_content, artifact_digest = _validated_artifact(
            payload.get("artifact_content"), payload.get("artifact_sha256")
        )
        del artifact_content
        if (
            _provider_result_identifier(result.get("job_id"), "job_id")
            != payload.get("job_id")
            or _provider_result_identifier(
                result.get("application_id"), "application_id"
            )
            != payload.get("application_id")
            or _validated_sha256(result.get("artifact_sha256"), "artifact_sha256")
            != artifact_digest
        ):
            raise ValueError("Durable submission result does not match its intent.")
        _provider_result_identifier(
            result.get("provider_submission_id"),
            "provider_submission_id",
            maximum=1_000,
        )
        if candidate_snapshot_sha256 is not None:
            if (
                _validated_sha256(
                    result.get("candidate_snapshot_sha256"),
                    "candidate_snapshot_sha256",
                )
                != candidate_snapshot_sha256
            ):
                raise ValueError(
                    "Durable submission result does not match its candidate snapshot."
                )
        return result

    @staticmethod
    def _validated_legacy_result(
        operation: ExternalActionOperation,
        payload: Mapping[str, Any],
    ) -> Mapping[str, Any]:
        """Replay a pre-upgrade success without inventing snapshot-binding evidence."""
        if operation.result is not None and "candidate_snapshot_sha256" in operation.result:
            raise ValueError(
                "Legacy submission result unexpectedly claims snapshot-binding evidence."
            )
        return ApplicationSubmissionService._validated_result(
            operation,
            payload,
            candidate_snapshot_sha256=None,
            strict_schema=False,
        )

    def resolve_reconciliation(
        self,
        operation_id: str,
        *,
        submitted: bool,
        provider_submission_id: str | None = None,
    ) -> ExternalActionOperation:
        """Resolve an ambiguous submission after explicit provider-side verification."""
        operation_id = self._identifier(operation_id, "operation_id")
        if not isinstance(submitted, bool):
            raise TypeError("submitted must be a boolean.")
        operation = self._external_actions.get(operation_id)
        if operation is None:
            raise KeyError(f"Unknown application submission operation: {operation_id!r}")
        if operation.action_type != "application.submit":
            raise ValueError("Operation is not an application submission.")
        if operation.status == ExternalActionStatus.IN_PROGRESS:
            operation = self._external_actions.execute(
                operation_id,
                human_approved=True,
            )
        if submitted and operation.status == ExternalActionStatus.SUCCEEDED:
            payload = dict(operation.payload)
            candidate_digest = (
                _validated_sha256(
                    payload.get("candidate_snapshot_sha256"),
                    "candidate_snapshot_sha256",
                )
                if "candidate_snapshot_sha256" in payload
                else None
            )
            result = (
                self._validated_legacy_result(operation, payload)
                if candidate_digest is None
                else self._validated_result(
                    operation,
                    payload,
                    candidate_snapshot_sha256=candidate_digest,
                )
            )
            expected_provider = _provider_result_identifier(
                provider_submission_id,
                "provider_submission_id",
                maximum=1_000,
            )
            if result.get("provider_submission_id") != expected_provider:
                raise ValueError(
                    "Resolved submission does not match provider_submission_id."
                )
            return operation
        if not submitted and operation.status == ExternalActionStatus.PREPARED:
            if provider_submission_id is not None:
                raise ValueError(
                    "provider_submission_id must be omitted when no submission occurred."
                )
            # Reconciliation may have persisted PREPARED before the candidate
            # snapshot advanced. Recheck authoritative absence on every retry;
            # never let a stale request bypass newly corrupted provider evidence.
            self._verify_provider_evidence(
                operation_id, operation.payload, submitted, provider_submission_id
            )
            return operation
        if operation.status != ExternalActionStatus.RECONCILIATION_REQUIRED:
            raise ValueError("Application submission is not awaiting reconciliation.")
        self._verify_provider_evidence(
            operation_id, operation.payload, submitted, provider_submission_id
        )
        if submitted:
            payload = dict(operation.payload)
            artifact_content, artifact_digest = _validated_artifact(
                payload.get("artifact_content"),
                payload.get("artifact_sha256"),
            )
            del artifact_content
            job_id = self._identifier(payload.get("job_id"), "job_id")
            application_id = self._identifier(
                payload.get("application_id"), "application_id"
            )
            provider_id = _provider_result_identifier(
                provider_submission_id,
                "provider_submission_id",
                maximum=1_000,
            )
            result = {
                "job_id": job_id,
                "application_id": application_id,
                "provider_submission_id": provider_id,
                "artifact_sha256": artifact_digest,
            }
            if "candidate_snapshot_sha256" in payload:
                result["candidate_snapshot_sha256"] = _validated_sha256(
                    payload.get("candidate_snapshot_sha256"),
                    "candidate_snapshot_sha256",
                )
            return self._external_actions.resolve_reconciliation(
                operation_id,
                confirmed_succeeded=True,
                result=result,
            )
        if provider_submission_id is not None:
            raise ValueError(
                "provider_submission_id must be omitted when no submission occurred."
            )
        return self._external_actions.resolve_reconciliation(
            operation_id,
            confirmed_succeeded=False,
        )

    def _verify_provider_evidence(
        self,
        operation_id: str,
        payload: Mapping[str, Any],
        submitted: bool,
        claimed_provider_id: str | None,
    ) -> None:
        """Fail closed unless provider evidence confirms the claimed outcome exactly."""
        if self._verifier is None:
            return
        try:
            evidence = self._verifier(operation_id)
        except Exception as exc:
            raise ReconciliationEvidenceError("Provider evidence lookup failed.") from exc
        if not isinstance(evidence, SubmissionEvidence):
            raise ReconciliationEvidenceError("Provider evidence is malformed.")
        if evidence.state == EvidenceState.UNKNOWN:
            raise ReconciliationEvidenceError("Provider evidence is inconclusive.")
        if not submitted:
            if evidence.state != EvidenceState.ABSENT_CONFIRMED:
                raise ReconciliationEvidenceError(
                    "Provider has not confirmed that no submission occurred."
                )
            return
        if evidence.state != EvidenceState.PRESENT:
            raise ReconciliationEvidenceError("Provider holds no evidence of a submission.")
        expected = {
            "job_id": evidence.job_id,
            "application_id": evidence.application_id,
            "artifact_sha256": evidence.artifact_sha256,
        }
        if "candidate_snapshot_sha256" in payload:
            expected["candidate_snapshot_sha256"] = evidence.candidate_snapshot_sha256
        if any(payload.get(key) != value for key, value in expected.items()):
            raise ReconciliationEvidenceError("Provider evidence conflicts with the intent.")
        if claimed_provider_id != evidence.provider_submission_id:
            raise ReconciliationEvidenceError(
                "Claimed provider submission ID does not match provider evidence."
            )

    @staticmethod
    def _identifier(value: str, field: str) -> str:
        if not isinstance(value, str):
            raise TypeError(f"{field} must be text.")
        normalized = value.strip()
        if not normalized or len(normalized) > 200:
            raise ValueError(f"{field} must be a non-empty string of at most 200 characters.")
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in normalized):
            raise ValueError(f"{field} contains forbidden control characters.")
        if any(0xD800 <= ord(ch) <= 0xDFFF for ch in normalized):
            raise ValueError(f"{field} contains a forbidden Unicode surrogate.")
        return normalized


class FakeApplicationSubmissionAdapter:
    """Deterministic no-I/O submission provider for tests and local development."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []
        self.artifacts: dict[str, tuple[str, str]] = {}
        self.candidate_snapshots: dict[str, str] = {}
        self._results: dict[str, Mapping[str, Any]] = {}
        self.failure: Exception | None = None

    @property
    def is_dry_run(self) -> bool:
        return True

    def submit(
        self,
        operation_id: str,
        job_id: str,
        application_id: str,
        artifact_content: str,
        artifact_sha256: str,
        candidate_snapshot_sha256: str,
    ) -> Mapping[str, Any]:
        existing = self._results.get(operation_id)
        if existing is not None:
            return existing
        self.calls.append((operation_id, job_id, application_id))
        self.artifacts[operation_id] = (artifact_content, artifact_sha256)
        self.candidate_snapshots[operation_id] = candidate_snapshot_sha256
        if self.failure is not None:
            raise PreSubmissionError(str(self.failure)) from self.failure
        result = {
            "job_id": job_id,
            "application_id": application_id,
            "provider_submission_id": f"fake:{application_id}",
            "artifact_sha256": artifact_sha256,
            "candidate_snapshot_sha256": candidate_snapshot_sha256,
        }
        self._results[operation_id] = result
        return result
