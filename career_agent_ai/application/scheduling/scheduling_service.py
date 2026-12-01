"""Scheduling and interview coordination use cases."""

from __future__ import annotations

import hmac
import re
from datetime import datetime
from typing import Any, Mapping

from career_agent_ai.application.external_actions import (
    AmbiguousExternalActionError,
    ExternalActionOperation,
    ExternalActionService,
    ExternalActionStatus,
)
from career_agent_ai.application.external_actions.external_action_repository import (
    OperationConflictError,
)

from .calendar_adapter import (
    CalendarAdapter,
    CalendarEvidence,
    CalendarEvidenceState,
    CalendarReconciliationEvidenceError,
    PreCalendarActionError,
)
from .models import (
    HumanScheduleView,
    ScheduleEvent,
    ScheduleEventType,
    ScheduleStatus,
    normalize_aware_datetime,
    validate_provider_identifier,
    validate_schedule_identifier,
    validate_timezone_name,
)
from .scheduling_repository import (
    SchedulingConflictError,
    SchedulingOperationConflict,
    SchedulingRepository,
)
from .calendar_action_fingerprint import calendar_action_fingerprint


def _serialize_schedule_event(event: ScheduleEvent) -> dict[str, Any]:
    return {
        "event_id": event.event_id,
        "candidate_id": event.candidate_id,
        "employer_name": event.employer_name,
        "event_type": event.event_type.value,
        "location": event.location,
        "start_at": event.start_at.isoformat(),
        "end_at": None if event.end_at is None else event.end_at.isoformat(),
        "timezone_name": event.timezone_name,
        "status": event.status.value,
        "provider_event_id": event.provider_event_id,
        "application_id": event.application_id,
        "version": event.version,
        "created_at": event.created_at.isoformat(),
        "updated_at": event.updated_at.isoformat(),
    }


def _deserialize_schedule_event(value: object) -> ScheduleEvent:
    """Strictly rebuild one durable scheduling outcome snapshot."""
    if not isinstance(value, Mapping):
        raise ValueError("Stored scheduling outcome snapshot is malformed.")

    def required_text(field: str) -> str:
        raw = value[field]
        if not isinstance(raw, str):
            raise TypeError(f"{field} must be text.")
        return raw

    def optional_text(field: str) -> str | None:
        raw = value.get(field)
        if raw is None:
            return None
        if not isinstance(raw, str):
            raise TypeError(f"{field} must be text or null.")
        return raw

    try:
        raw_end = value.get("end_at")
        if raw_end is not None and not isinstance(raw_end, str):
            raise TypeError("end_at must be text or null.")
        raw_version = value["version"]
        if (
            not isinstance(raw_version, int)
            or isinstance(raw_version, bool)
            or raw_version < 1
        ):
            raise TypeError("version must be a positive integer.")
        return ScheduleEvent(
            event_id=required_text("event_id"),
            candidate_id=required_text("candidate_id"),
            employer_name=required_text("employer_name"),
            event_type=ScheduleEventType(required_text("event_type")),
            location=required_text("location"),
            start_at=datetime.fromisoformat(required_text("start_at")),
            end_at=None if raw_end is None else datetime.fromisoformat(raw_end),
            timezone_name=required_text("timezone_name"),
            status=ScheduleStatus(required_text("status")),
            provider_event_id=optional_text("provider_event_id"),
            application_id=optional_text("application_id"),
            version=raw_version,
            created_at=datetime.fromisoformat(required_text("created_at")),
            updated_at=datetime.fromisoformat(required_text("updated_at")),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Stored scheduling outcome snapshot is malformed.") from exc


class _CalendarActionAdapter:
    def __init__(
        self, provider: CalendarAdapter, repository: SchedulingRepository
    ) -> None:
        self._provider = provider
        self._repository = repository

    def execute(
        self, operation_id: str, action_type: str, payload: Mapping[str, Any]
    ) -> Mapping[str, Any]:
        event_id = str(payload["event_id"])
        event = self._repository.get(event_id)
        if event is None:
            raise ValueError("Prepared scheduling event no longer exists.")

        allowed = self._allowed_statuses(action_type)
        expected_version = self._prepared_version(payload)
        target_start: datetime | None = None
        target_end: datetime | None = None
        target_timezone: str | None = None
        if action_type == "calendar.accept":
            target_start, target_end, target_timezone = self._prepared_source_slot(payload)
        elif action_type == "calendar.reschedule":
            target_start = normalize_aware_datetime(
                datetime.fromisoformat(str(payload["start_at"])), "start_at"
            )
            raw_end = payload.get("end_at")
            target_end = (
                None
                if raw_end is None
                else normalize_aware_datetime(
                    datetime.fromisoformat(str(raw_end)), "end_at"
                )
            )
            target_timezone = validate_timezone_name(str(payload["timezone_name"]))
        claimed = self._repository.claim_action(
            event_id,
            operation_id,
            allowed,
            expected_version=expected_version,
            reservation_start=target_start,
            reservation_end=target_end,
            enforce_conflicts=action_type in {"calendar.accept", "calendar.reschedule"},
        )
        try:
            self._validate_prepared_source(claimed, payload)
        except Exception:
            self._release_after_definite_failure(event_id, operation_id)
            raise

        try:
            if action_type == "calendar.accept":
                delivered = self._provider.accept(operation_id, claimed)
            elif action_type == "calendar.decline":
                delivered = self._provider.decline(operation_id, claimed)
            elif action_type == "calendar.reschedule":
                if target_start is None or target_timezone is None:
                    raise ValueError("Reschedule target was not prepared.")
                delivered = self._provider.reschedule(
                    operation_id,
                    claimed,
                    target_start,
                    target_end,
                    target_timezone,
                )
            else:
                raise ValueError("Unsupported calendar action type.")
        except PreCalendarActionError:
            self._release_after_definite_failure(event_id, operation_id)
            raise
        except Exception as exc:
            raise AmbiguousExternalActionError(
                "Calendar provider outcome is uncertain and requires reconciliation."
            ) from exc

        try:
            updated = self._validated_transition(action_type, claimed, delivered, payload)
            persisted = self._repository.complete_action(
                updated, operation_id, expected_version=claimed.version
            )
        except Exception as exc:
            raise AmbiguousExternalActionError(
                "Calendar provider may have completed the action, but its outcome "
                "could not be persisted."
            ) from exc
        return {
            "event_id": persisted.event_id,
            "status": persisted.status.value,
            "provider_event_id": persisted.provider_event_id,
            "event_snapshot": _serialize_schedule_event(persisted),
        }

    def _release_after_definite_failure(
        self, event_id: str, operation_id: str
    ) -> None:
        try:
            self._repository.release_action(event_id, operation_id)
        except Exception as exc:
            raise AmbiguousExternalActionError(
                "Calendar provider did not complete the action, but local claim "
                "cleanup could not be confirmed."
            ) from exc

    @staticmethod
    def _prepared_version(payload: Mapping[str, Any]) -> int:
        raw = payload.get("event_version")
        if not isinstance(raw, int) or isinstance(raw, bool) or raw < 1:
            raise ValueError("Prepared scheduling intent has an invalid event_version.")
        return raw

    @staticmethod
    def _prepared_source_slot(
        payload: Mapping[str, Any],
    ) -> tuple[datetime, datetime | None, str]:
        start = normalize_aware_datetime(
            datetime.fromisoformat(str(payload["event_start_at"])), "event_start_at"
        )
        raw_end = payload.get("event_end_at")
        end = (
            None
            if raw_end is None
            else normalize_aware_datetime(
                datetime.fromisoformat(str(raw_end)), "event_end_at"
            )
        )
        timezone_name = validate_timezone_name(str(payload["event_timezone_name"]))
        return start, end, timezone_name

    @classmethod
    def _validate_prepared_source(
        cls, event: ScheduleEvent, payload: Mapping[str, Any]
    ) -> None:
        expected_start, expected_end, expected_timezone = cls._prepared_source_slot(payload)
        expected_status = ScheduleStatus(str(payload["event_status"]))
        if (
            event.version != cls._prepared_version(payload)
            or event.start_at != expected_start
            or event.end_at != expected_end
            or event.timezone_name != expected_timezone
            or event.status != expected_status
        ):
            raise ValueError("Prepared scheduling intent no longer matches the event.")

    @staticmethod
    def _allowed_statuses(action_type: str) -> tuple[ScheduleStatus, ...]:
        if action_type in {"calendar.accept", "calendar.decline"}:
            return (ScheduleStatus.PROPOSED, ScheduleStatus.RESCHEDULE_REQUESTED)
        if action_type == "calendar.reschedule":
            return (
                ScheduleStatus.PROPOSED,
                ScheduleStatus.ACCEPTED,
                ScheduleStatus.RESCHEDULE_REQUESTED,
            )
        raise ValueError("Unsupported calendar action type.")

    @staticmethod
    def _validated_transition(
        action_type: str,
        prepared: ScheduleEvent,
        delivered: ScheduleEvent,
        payload: Mapping[str, Any],
    ) -> ScheduleEvent:
        if not isinstance(delivered, ScheduleEvent):
            raise ValueError("Calendar provider returned malformed event data.")
        immutable_expected = (
            prepared.event_id,
            prepared.candidate_id,
            prepared.employer_name,
            prepared.event_type,
            prepared.location,
            prepared.application_id,
            prepared.created_at,
        )
        immutable_actual = (
            delivered.event_id,
            delivered.candidate_id,
            delivered.employer_name,
            delivered.event_type,
            delivered.location,
            delivered.application_id,
            delivered.created_at,
        )
        if immutable_actual != immutable_expected:
            raise ValueError("Calendar provider changed immutable event intent.")
        if (
            prepared.provider_event_id is not None
            and delivered.provider_event_id != prepared.provider_event_id
        ):
            raise ValueError("Calendar provider changed provider_event_id.")

        if action_type == "calendar.accept":
            expected_status = ScheduleStatus.ACCEPTED
            start_at = prepared.start_at
            end_at = prepared.end_at
            timezone_name = prepared.timezone_name
        elif action_type == "calendar.decline":
            expected_status = ScheduleStatus.DECLINED
            start_at = prepared.start_at
            end_at = prepared.end_at
            timezone_name = prepared.timezone_name
        else:
            expected_status = ScheduleStatus.RESCHEDULE_REQUESTED
            start_at = normalize_aware_datetime(
                datetime.fromisoformat(str(payload["start_at"])), "start_at"
            )
            raw_end = payload.get("end_at")
            end_at = (
                None
                if raw_end is None
                else normalize_aware_datetime(
                    datetime.fromisoformat(str(raw_end)), "end_at"
                )
            )
            timezone_name = validate_timezone_name(str(payload["timezone_name"]))

        if delivered.status != expected_status:
            raise ValueError("Calendar provider returned an unexpected status.")
        if (
            delivered.start_at != start_at
            or delivered.end_at != end_at
            or delivered.timezone_name != timezone_name
        ):
            raise ValueError("Calendar provider changed the requested event slot.")

        return prepared.transition(
            expected_status,
            start_at=start_at,
            end_at=end_at,
            clear_end=(action_type == "calendar.reschedule" and end_at is None),
            timezone_name=timezone_name,
            provider_event_id=delivered.provider_event_id,
        )


class SchedulingService:
    """Coordinate durable scheduling while preserving explicit human control."""

    def __init__(
        self,
        repository: SchedulingRepository,
        provider: CalendarAdapter,
        external_actions: ExternalActionService,
        *,
        require_provider_evidence: bool = False,
    ) -> None:
        if not isinstance(require_provider_evidence, bool):
            raise TypeError("require_provider_evidence must be a boolean.")
        verifier = getattr(provider, "verify_calendar_action", None)
        if require_provider_evidence and not callable(verifier):
            raise TypeError("Provider does not support calendar evidence verification.")
        self._repository = repository
        self._provider = provider
        self._external_actions = external_actions
        self._verifier = verifier if require_provider_evidence else None

    @staticmethod
    def action_adapter(
        provider: CalendarAdapter, repository: SchedulingRepository
    ) -> _CalendarActionAdapter:
        """Build the crash-safe external-action bridge for calendar operations."""
        return _CalendarActionAdapter(provider, repository)

    def add_event(self, event: ScheduleEvent) -> ScheduleEvent:
        """Persist a proposed/imported event without any external side effect."""
        return self._repository.create(event)

    def get_event(self, event_id: str) -> ScheduleEvent:
        """Return one persisted event or raise KeyError when it does not exist."""
        event = self._repository.get(event_id)
        if event is None:
            raise KeyError(f"Unknown scheduling event: {event_id!r}")
        return event

    def human_view(self, event_id: str) -> HumanScheduleView:
        """Return exact employer/location/local-time details for human action."""
        return HumanScheduleView.from_event(self.get_event(event_id))

    def conflicts_for(self, event_id: str) -> tuple[ScheduleEvent, ...]:
        """Return active events that overlap the supplied event's current slot."""
        event = self.get_event(event_id)
        return self._repository.find_conflicts(
            event.candidate_id,
            event.start_at,
            event.end_at,
            exclude_event_id=event.event_id,
        )

    def get_operation(self, operation_id: str) -> ExternalActionOperation | None:
        """Return durable calendar operation state without executing it."""
        return self._external_actions.get(operation_id)

    def resolve_candidate_action_reconciliation(
        self,
        event_id: str,
        candidate_id: str,
        *,
        action_kind: str,
        source_state_version: int,
        action_fingerprint: str,
    ) -> ExternalActionOperation:
        """Resolve an owned action using exact sandbox evidence, including pointerless recovery."""
        event_id = validate_schedule_identifier(event_id, "event_id")
        candidate_id = validate_schedule_identifier(candidate_id, "candidate_id")
        action_types = {
            "accept": "calendar.accept",
            "decline": "calendar.decline",
            "reschedule": "calendar.reschedule",
        }
        if not isinstance(action_kind, str) or action_kind not in action_types:
            raise ValueError("Unsupported candidate calendar action kind.")
        if (
            type(source_state_version) is not int
            or not 1 <= source_state_version <= (1 << 63) - 1
        ):
            raise ValueError("source_state_version must be a positive SQLite integer.")
        if (
            not isinstance(action_fingerprint, str)
            or re.fullmatch(r"[0-9a-f]{64}", action_fingerprint) is None
        ):
            raise ValueError("action_fingerprint must be a lowercase SHA-256 digest.")

        event = self.get_event(event_id)
        if event.candidate_id != candidate_id:
            raise KeyError("Candidate schedule action was not found.")
        active_operation_id = self._repository.get_active_action_operation_id(
            event_id, candidate_id
        )
        expected_action_type = action_types[action_kind]
        pointerless = (
            active_operation_id is None
            and action_kind in {"accept", "reschedule"}
        )
        if active_operation_id is None:
            if not pointerless:
                raise KeyError("Candidate schedule action was not found.")
            matches = self._external_actions.find_reconciliation_required_for_event(
                event_id,
                source_state_version,
                action_type=expected_action_type,
            )
            if not matches:
                raise SchedulingOperationConflict(
                    "No exact pointerless calendar action is awaiting reconciliation."
                )
            if len(matches) != 1:
                raise SchedulingOperationConflict(
                    "Pointerless calendar action must have exactly one matching operation."
                )
            operation = matches[0]
            operation_id = operation.operation_id
        else:
            operation_id = active_operation_id
            operation = self._external_actions.get(operation_id)
        if operation is None:
            raise SchedulingOperationConflict("Active calendar operation is missing.")
        if (
            operation.action_type != expected_action_type
            or operation.status != ExternalActionStatus.RECONCILIATION_REQUIRED
        ):
            raise SchedulingOperationConflict(
                f"Candidate {action_kind} is not awaiting reconciliation."
            )

        source_fields = {
            "event_id",
            "event_version",
            "event_start_at",
            "event_end_at",
            "event_timezone_name",
            "event_status",
        }
        target_fields = (
            {"start_at", "end_at", "timezone_name"}
            if action_kind == "reschedule"
            else set()
        )
        try:
            if operation.payload.get("event_id") != event_id:
                raise ValueError("Prepared calendar payload targets a different event.")
            if set(operation.payload) != source_fields | target_fields:
                raise ValueError("Prepared calendar payload has unexpected fields.")
            prepared_version = _CalendarActionAdapter._prepared_version(operation.payload)
            if pointerless:
                source_status = operation.payload.get("event_status")
                allowed_source_statuses = (
                    {
                        ScheduleStatus.PROPOSED.value,
                        ScheduleStatus.RESCHEDULE_REQUESTED.value,
                    }
                    if action_kind == "accept"
                    else {
                        ScheduleStatus.PROPOSED.value,
                        ScheduleStatus.ACCEPTED.value,
                        ScheduleStatus.RESCHEDULE_REQUESTED.value,
                    }
                )
                target_status = (
                    ScheduleStatus.ACCEPTED
                    if action_kind == "accept"
                    else ScheduleStatus.RESCHEDULE_REQUESTED
                )
                if (
                    source_status not in allowed_source_statuses
                    or event.status != target_status
                    or event.version != source_state_version + 1
                ):
                    raise ValueError("Pointerless calendar action is not at its exact target state.")
                source_start, source_end, source_timezone = (
                    _CalendarActionAdapter._prepared_source_slot(operation.payload)
                )
                if action_kind == "accept":
                    target_start, target_end, target_timezone = (
                        source_start, source_end, source_timezone
                    )
                else:
                    target_start = normalize_aware_datetime(
                        datetime.fromisoformat(str(operation.payload["start_at"])),
                        "start_at",
                    )
                    raw_end = operation.payload.get("end_at")
                    target_end = (
                        None
                        if raw_end is None
                        else normalize_aware_datetime(
                            datetime.fromisoformat(str(raw_end)), "end_at"
                        )
                    )
                    target_timezone = validate_timezone_name(
                        str(operation.payload["timezone_name"])
                    )
                if (
                    event.start_at != target_start
                    or event.end_at != target_end
                    or event.timezone_name != target_timezone
                ):
                    raise ValueError("Pointerless calendar action changed the approved target slot.")
            else:
                _CalendarActionAdapter._validate_prepared_source(event, operation.payload)
            expected_fingerprint = calendar_action_fingerprint(
                operation.operation_id,
                operation.action_type,
                operation.payload,
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise SchedulingOperationConflict(
                f"Candidate {action_kind} source snapshot is no longer valid."
            ) from exc
        if (
            prepared_version != source_state_version
            or (
                not pointerless
                and event.version != source_state_version
            )
            or (
                pointerless
                and event.version != source_state_version + 1
            )
            or not hmac.compare_digest(action_fingerprint, expected_fingerprint)
        ):
            raise SchedulingOperationConflict(
                "Candidate calendar action changed; reload the recovery inbox."
            )
        try:
            return self.resolve_reconciliation(
                operation_id,
                completed=True,
                expected_active_operation_id=(
                    None if pointerless else operation_id
                ),
                expected_event_version=(
                    source_state_version + 1 if pointerless else None
                ),
                require_no_active_action=pointerless,
            )
        except CalendarReconciliationEvidenceError:
            raise
        except (KeyError, OperationConflictError, TypeError, ValueError) as exc:
            raise SchedulingOperationConflict(
                f"Candidate {action_kind} could not be reconciled against the current event."
            ) from exc

    def resolve_reconciliation(
        self,
        operation_id: str,
        *,
        completed: bool,
        provider_event_id: str | None = None,
        expected_active_operation_id: str | None = None,
        expected_event_version: int | None = None,
        require_no_active_action: bool = False,
    ) -> ExternalActionOperation:
        """Resolve a provider-verified ambiguous calendar outcome safely."""
        if not isinstance(completed, bool):
            raise TypeError("completed must be a boolean.")
        operation = self._external_actions.get(operation_id)
        if operation is None:
            raise KeyError(f"Unknown calendar operation: {operation_id!r}")
        if operation.action_type not in {
            "calendar.accept",
            "calendar.decline",
            "calendar.reschedule",
        }:
            raise ValueError("Operation is not a calendar action.")
        if provider_event_id is not None:
            provider_event_id = validate_provider_identifier(
                provider_event_id, "provider_event_id"
            )
        if expected_active_operation_id is not None:
            expected_active_operation_id = validate_schedule_identifier(
                expected_active_operation_id, "expected_active_operation_id"
            )
        if expected_event_version is not None and (
            type(expected_event_version) is not int
            or not 1 <= expected_event_version <= (1 << 63) - 1
        ):
            raise ValueError("expected_event_version must be a positive SQLite integer.")
        if not isinstance(require_no_active_action, bool):
            raise TypeError("require_no_active_action must be a boolean.")
        if completed and operation.status == ExternalActionStatus.SUCCEEDED:
            if operation.result is None:
                raise ValueError("Resolved calendar operation has no durable result.")
            persisted_provider = operation.result.get("provider_event_id")
            if (
                provider_event_id is not None
                and persisted_provider not in {None, provider_event_id}
            ):
                raise ValueError(
                    "Resolved calendar operation does not match provider_event_id."
                )
            if provider_event_id is not None and persisted_provider is None:
                event_id = validate_schedule_identifier(
                    str(operation.payload.get("event_id", "")), "event_id"
                )
                current = self.get_event(event_id)
                if current.provider_event_id not in {None, provider_event_id}:
                    raise ValueError(
                        "Verified provider_event_id conflicts with persisted event."
                    )
                if current.provider_event_id is None:
                    current = self._repository.attach_provider_event_id(
                        current.event_id,
                        provider_event_id,
                        expected_version=current.version,
                    )
                enriched_result = dict(operation.result)
                enriched_result["event_id"] = current.event_id
                enriched_result["status"] = current.status.value
                enriched_result["provider_event_id"] = current.provider_event_id
                enriched_result["event_snapshot"] = _serialize_schedule_event(current)
                return self._external_actions.replace_succeeded_result(
                    operation_id,
                    enriched_result,
                )
            return operation
        if not completed and operation.status == ExternalActionStatus.PREPARED:
            if provider_event_id is not None:
                raise ValueError(
                    "provider_event_id must be omitted when no calendar effect occurred."
                )
            return operation
        if operation.status != ExternalActionStatus.RECONCILIATION_REQUIRED:
            raise ValueError("Calendar operation is not awaiting reconciliation.")
        event_id = validate_schedule_identifier(
            str(operation.payload.get("event_id", "")), "event_id"
        )
        current = self.get_event(event_id)
        if (
            expected_event_version is not None
            and current.version != expected_event_version
        ):
            raise SchedulingOperationConflict(
                "Calendar event changed before pointerless reconciliation completed."
            )
        if require_no_active_action and (
            self._repository.get_active_action_operation_id(
                event_id, current.candidate_id
            ) is not None
        ):
            raise SchedulingOperationConflict(
                "A new calendar action claimed the event during pointerless reconciliation."
            )
        active_operation_id = None
        if expected_active_operation_id is not None:
            active_operation_id = self._repository.get_active_action_operation_id(
                event_id, current.candidate_id
            )
            if active_operation_id not in {expected_active_operation_id, None}:
                raise SchedulingOperationConflict(
                    "Calendar event is now owned by a different action."
                )
        provider_event_id = self._verify_provider_evidence(
            operation, current, completed, provider_event_id
        )
        if expected_event_version is not None or require_no_active_action:
            current = self.get_event(event_id)
            if (
                expected_event_version is not None
                and current.version != expected_event_version
            ):
                raise SchedulingOperationConflict(
                    "Calendar event changed while provider evidence was being verified."
                )
            if require_no_active_action and (
                self._repository.get_active_action_operation_id(
                    event_id, current.candidate_id
                ) is not None
            ):
                raise SchedulingOperationConflict(
                    "A new calendar action claimed the event during pointerless reconciliation."
                )
        if not completed:
            if provider_event_id is not None:
                raise ValueError(
                    "provider_event_id must be omitted when no calendar effect occurred."
                )
            _CalendarActionAdapter._validate_prepared_source(
                current,
                operation.payload,
            )
            return self._external_actions.resolve_reconciliation(
                operation_id,
                confirmed_succeeded=False,
            )
        source_version = _CalendarActionAdapter._prepared_version(operation.payload)
        action_type = operation.action_type
        if action_type == "calendar.accept":
            expected_status = ScheduleStatus.ACCEPTED
            target_start, target_end, target_timezone = (
                _CalendarActionAdapter._prepared_source_slot(operation.payload)
            )
        elif action_type == "calendar.decline":
            expected_status = ScheduleStatus.DECLINED
            target_start, target_end, target_timezone = (
                _CalendarActionAdapter._prepared_source_slot(operation.payload)
            )
        else:
            expected_status = ScheduleStatus.RESCHEDULE_REQUESTED
            target_start = normalize_aware_datetime(
                datetime.fromisoformat(str(operation.payload["start_at"])), "start_at"
            )
            raw_end = operation.payload.get("end_at")
            target_end = (
                None
                if raw_end is None
                else normalize_aware_datetime(
                    datetime.fromisoformat(str(raw_end)), "end_at"
                )
            )
            target_timezone = validate_timezone_name(
                str(operation.payload["timezone_name"])
            )

        already_completed = (
            current.status == expected_status
            and current.start_at == target_start
            and current.end_at == target_end
            and current.timezone_name == target_timezone
        )
        if (
            expected_active_operation_id is not None
            and active_operation_id is None
            and not already_completed
        ):
            raise SchedulingOperationConflict(
                "Calendar action claim disappeared before reconciliation."
            )
        if not already_completed:
            _CalendarActionAdapter._validate_prepared_source(current, operation.payload)
            updated = current.transition(
                expected_status,
                start_at=target_start,
                end_at=target_end,
                clear_end=(action_type == "calendar.reschedule" and target_end is None),
                timezone_name=target_timezone,
                provider_event_id=provider_event_id or current.provider_event_id,
            )
            current = self._repository.complete_action(
                updated,
                operation_id,
                expected_version=source_version,
            )
        elif (
            provider_event_id is not None
            and current.provider_event_id not in {None, provider_event_id}
        ):
            raise ValueError("Verified provider_event_id conflicts with persisted event.")
        elif provider_event_id is not None and current.provider_event_id is None:
            current = self._repository.attach_provider_event_id(
                current.event_id,
                provider_event_id,
                expected_version=current.version,
            )

        return self._external_actions.resolve_reconciliation(
            operation_id,
            confirmed_succeeded=True,
            result={
                "event_id": current.event_id,
                "status": current.status.value,
                "provider_event_id": current.provider_event_id,
                "event_snapshot": _serialize_schedule_event(current),
            },
        )

    def _verify_provider_evidence(
        self,
        operation: ExternalActionOperation,
        current: ScheduleEvent,
        completed: bool,
        claimed_provider_event_id: str | None,
    ) -> str | None:
        if self._verifier is None:
            return claimed_provider_event_id
        try:
            evidence = self._verifier(operation.operation_id)
        except Exception as exc:
            raise CalendarReconciliationEvidenceError(
                "Calendar provider evidence lookup failed."
            ) from exc
        if not isinstance(evidence, CalendarEvidence):
            raise CalendarReconciliationEvidenceError(
                "Calendar provider evidence is malformed."
            )
        if evidence.state == CalendarEvidenceState.UNKNOWN:
            raise CalendarReconciliationEvidenceError(
                "Calendar provider evidence is inconclusive."
            )
        if not completed:
            if evidence.state != CalendarEvidenceState.ABSENT_CONFIRMED:
                raise CalendarReconciliationEvidenceError(
                    "Provider has not confirmed that no calendar effect occurred."
                )
            return None
        if evidence.state != CalendarEvidenceState.PRESENT or evidence.event is None:
            raise CalendarReconciliationEvidenceError(
                "Provider holds no evidence of the calendar action."
            )
        delivered = evidence.event
        immutable_current = (
            current.event_id, current.candidate_id, current.employer_name,
            current.event_type, current.location, current.application_id,
            current.created_at,
        )
        immutable_delivered = (
            delivered.event_id, delivered.candidate_id, delivered.employer_name,
            delivered.event_type, delivered.location, delivered.application_id,
            delivered.created_at,
        )
        if immutable_delivered != immutable_current:
            raise CalendarReconciliationEvidenceError(
                "Calendar provider evidence conflicts with the prepared event."
            )
        action_type = operation.action_type
        if action_type == "calendar.accept":
            expected_status = ScheduleStatus.ACCEPTED
            expected_start, expected_end, expected_timezone = (
                _CalendarActionAdapter._prepared_source_slot(operation.payload)
            )
        elif action_type == "calendar.decline":
            expected_status = ScheduleStatus.DECLINED
            expected_start, expected_end, expected_timezone = (
                _CalendarActionAdapter._prepared_source_slot(operation.payload)
            )
        else:
            expected_status = ScheduleStatus.RESCHEDULE_REQUESTED
            expected_start = normalize_aware_datetime(
                datetime.fromisoformat(str(operation.payload["start_at"])), "start_at"
            )
            raw_end = operation.payload.get("end_at")
            expected_end = (
                None if raw_end is None else normalize_aware_datetime(
                    datetime.fromisoformat(str(raw_end)), "end_at"
                )
            )
            expected_timezone = validate_timezone_name(
                str(operation.payload["timezone_name"])
            )
        if (
            delivered.status != expected_status
            or delivered.start_at != expected_start
            or delivered.end_at != expected_end
            or delivered.timezone_name != expected_timezone
            or delivered.provider_event_id is None
        ):
            raise CalendarReconciliationEvidenceError(
                "Calendar provider evidence conflicts with the approved action."
            )
        if (
            current.provider_event_id is not None
            and delivered.provider_event_id != current.provider_event_id
        ):
            raise CalendarReconciliationEvidenceError(
                "Calendar provider evidence conflicts with the existing provider event ID."
            )
        if (
            claimed_provider_event_id is not None
            and claimed_provider_event_id != delivered.provider_event_id
        ):
            raise CalendarReconciliationEvidenceError(
                "Claimed provider event ID does not match provider evidence."
            )
        return delivered.provider_event_id

    def accept(
        self, operation_id: str, event_id: str, *, human_approved: bool
    ) -> ScheduleEvent | None:
        """Accept one exact persisted slot after explicit human approval.

        A repeated operation ID replays its durable outcome. A prepared operation is
        bound to the event version and slot that the human was asked to approve.
        """
        self._validate_human_approval(human_approved)
        operation_id = validate_schedule_identifier(operation_id, "operation_id")
        event_id = validate_schedule_identifier(event_id, "event_id")
        event = self.get_event(event_id)
        existing = self._external_actions.get(operation_id)
        if existing is not None:
            self._validate_existing_operation(existing.action_type, existing.payload, "calendar.accept", event_id)
            if existing.status == ExternalActionStatus.FAILED and human_approved:
                _CalendarActionAdapter._validate_prepared_source(event, existing.payload)
                self._external_actions.reopen_failed(operation_id)
            return self._execute(operation_id, human_approved)
        if event.status not in {
            ScheduleStatus.PROPOSED,
            ScheduleStatus.RESCHEDULE_REQUESTED,
        }:
            raise ValueError("Event is not awaiting acceptance.")
        conflicts = tuple(
            item
            for item in self.conflicts_for(event_id)
            if item.status
            in {ScheduleStatus.ACCEPTED, ScheduleStatus.RESCHEDULE_REQUESTED}
        )
        if conflicts:
            raise SchedulingConflictError(
                "Event conflicts with another committed scheduling event."
            )
        payload = {"event_id": event.event_id, **self._source_snapshot(event)}
        self._external_actions.prepare(operation_id, "calendar.accept", payload)
        return self._execute(operation_id, human_approved)

    def decline(
        self, operation_id: str, event_id: str, *, human_approved: bool
    ) -> ScheduleEvent | None:
        """Decline one exact persisted proposal after explicit human approval."""
        self._validate_human_approval(human_approved)
        operation_id = validate_schedule_identifier(operation_id, "operation_id")
        event_id = validate_schedule_identifier(event_id, "event_id")
        event = self.get_event(event_id)
        existing = self._external_actions.get(operation_id)
        if existing is not None:
            self._validate_existing_operation(existing.action_type, existing.payload, "calendar.decline", event_id)
            if existing.status == ExternalActionStatus.FAILED and human_approved:
                _CalendarActionAdapter._validate_prepared_source(event, existing.payload)
                self._external_actions.reopen_failed(operation_id)
            return self._execute(operation_id, human_approved)
        if event.status not in {
            ScheduleStatus.PROPOSED,
            ScheduleStatus.RESCHEDULE_REQUESTED,
        }:
            raise ValueError("Event is not awaiting a response.")
        payload = {"event_id": event.event_id, **self._source_snapshot(event)}
        self._external_actions.prepare(operation_id, "calendar.decline", payload)
        return self._execute(operation_id, human_approved)

    def reschedule(
        self,
        operation_id: str,
        event_id: str,
        *,
        start_at: datetime,
        end_at: datetime | None,
        timezone_name: str,
        human_approved: bool,
    ) -> ScheduleEvent | None:
        """Request one exact replacement slot after explicit human approval.

        Duplicate calls with the same operation ID must describe the same event and
        requested target slot; execution is bound to the original source version.
        """
        self._validate_human_approval(human_approved)
        operation_id = validate_schedule_identifier(operation_id, "operation_id")
        event_id = validate_schedule_identifier(event_id, "event_id")
        event = self.get_event(event_id)
        target_start = normalize_aware_datetime(start_at, "start_at")
        target_end = (
            None if end_at is None else normalize_aware_datetime(end_at, "end_at")
        )
        if target_end is not None and target_end <= target_start:
            raise ValueError("end_at must be later than start_at.")
        target_timezone = validate_timezone_name(timezone_name)
        existing = self._external_actions.get(operation_id)
        if existing is not None:
            self._validate_existing_operation(
                existing.action_type,
                existing.payload,
                "calendar.reschedule",
                event_id,
                target_start=target_start,
                target_end=target_end,
                target_timezone=target_timezone,
            )
            if existing.status == ExternalActionStatus.FAILED and human_approved:
                _CalendarActionAdapter._validate_prepared_source(event, existing.payload)
                self._external_actions.reopen_failed(operation_id)
            return self._execute(operation_id, human_approved)
        if event.status not in {
            ScheduleStatus.PROPOSED,
            ScheduleStatus.ACCEPTED,
            ScheduleStatus.RESCHEDULE_REQUESTED,
        }:
            raise ValueError("Event cannot be rescheduled from its current status.")
        conflicts = tuple(
            item
            for item in self._repository.find_conflicts(
                event.candidate_id,
                target_start,
                target_end,
                exclude_event_id=event.event_id,
            )
            if item.status
            in {ScheduleStatus.ACCEPTED, ScheduleStatus.RESCHEDULE_REQUESTED}
        )
        if conflicts:
            raise SchedulingConflictError(
                "Requested slot conflicts with another committed scheduling event."
            )
        payload: dict[str, Any] = {
            "event_id": event.event_id,
            **self._source_snapshot(event),
            "start_at": target_start.isoformat(),
            "end_at": None if target_end is None else target_end.isoformat(),
            "timezone_name": target_timezone,
        }
        self._external_actions.prepare(operation_id, "calendar.reschedule", payload)
        return self._execute(operation_id, human_approved)

    @staticmethod
    def _validate_human_approval(value: bool) -> None:
        """Reject untyped truthy approval values before scheduling intent mutation."""
        if not isinstance(value, bool):
            raise TypeError("human_approved must be a boolean.")

    @staticmethod
    def _source_snapshot(event: ScheduleEvent) -> dict[str, Any]:
        """Return immutable durable source-slot fields for a prepared action."""
        return {
            "event_version": event.version,
            "event_start_at": event.start_at.isoformat(),
            "event_end_at": None if event.end_at is None else event.end_at.isoformat(),
            "event_timezone_name": event.timezone_name,
            "event_status": event.status.value,
        }

    @staticmethod
    def _validate_existing_operation(
        actual_action_type: str,
        payload: Mapping[str, Any],
        expected_action_type: str,
        event_id: str,
        *,
        target_start: datetime | None = None,
        target_end: datetime | None = None,
        target_timezone: str | None = None,
    ) -> None:
        """Reject reuse of one operation ID for a different scheduling intent."""
        if actual_action_type != expected_action_type or str(payload.get("event_id")) != event_id:
            raise ValueError("operation_id is already bound to different scheduling intent.")
        if expected_action_type == "calendar.reschedule":
            stored_start = normalize_aware_datetime(
                datetime.fromisoformat(str(payload["start_at"])), "start_at"
            )
            raw_end = payload.get("end_at")
            stored_end = (
                None
                if raw_end is None
                else normalize_aware_datetime(
                    datetime.fromisoformat(str(raw_end)), "end_at"
                )
            )
            stored_timezone = validate_timezone_name(str(payload["timezone_name"]))
            if (
                stored_start != target_start
                or stored_end != target_end
                or stored_timezone != target_timezone
            ):
                raise ValueError(
                    "operation_id is already bound to a different reschedule target."
                )

    def _execute(
        self, operation_id: str, human_approved: bool
    ) -> ScheduleEvent | None:
        operation = self._external_actions.execute(
            operation_id, human_approved=human_approved
        )
        if operation.status != ExternalActionStatus.SUCCEEDED:
            return None
        if operation.result is None:
            raise ValueError("Successful calendar operation has no result.")
        snapshot = operation.result.get("event_snapshot")
        if snapshot is not None:
            return _deserialize_schedule_event(snapshot)

        current = self.get_event(str(operation.result["event_id"]))
        expected_status = str(operation.result.get("status", ""))
        if expected_status and current.status.value != expected_status:
            raise ValueError(
                "Stored legacy calendar outcome cannot be replayed safely after "
                "the event changed."
            )
        return current
