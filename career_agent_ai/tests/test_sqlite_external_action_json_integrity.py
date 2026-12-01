"""Fail-closed parsing for durable external-action JSON records."""

from __future__ import annotations

import pytest

from career_agent_ai.application.external_actions.external_action_operation import (
    ExternalActionOperation,
    ExternalActionStatus,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_external_action_repository import (
    SQLiteExternalActionOperationRepository,
)


@pytest.mark.parametrize(
    ("column", "corrupt_json", "complete_operation"),
    [
        (
            "payload_json",
            '{"candidate_id":"candidate-a","candidate_id":"candidate-b",'
            '"metadata":{"event_id":"event-a","event_id":"event-b"}}',
            False,
        ),
        (
            "result_json",
            '{"provider_event_id":"provider-event-a",'
            '"metadata":{"version":1,"version":2}}',
            True,
        ),
    ],
)
def test_get_rejects_duplicate_keys_in_persisted_intent_and_result_json(
    tmp_path, column, corrupt_json, complete_operation
):
    database = SQLiteDatabase(str(tmp_path / "duplicate-action-json.sqlite"))
    repository = SQLiteExternalActionOperationRepository(database)
    operation = ExternalActionOperation(
        operation_id="operation-1",
        action_type="calendar.accept",
        payload={"candidate_id": "candidate-1", "event_id": "event-1"},
    )
    repository.create(operation)

    if complete_operation:
        repository.transition(
            "operation-1",
            ExternalActionStatus.PREPARED,
            ExternalActionStatus.IN_PROGRESS,
        )
        repository.transition(
            "operation-1",
            ExternalActionStatus.IN_PROGRESS,
            ExternalActionStatus.SUCCEEDED,
            result={"provider_event_id": "provider-event-1"},
        )

    # The column is selected only from the fixed parameter set above.
    database.connection.execute(
        f"UPDATE external_action_operations SET {column} = ? WHERE operation_id = ?",
        (corrupt_json, "operation-1"),
    )
    database.connection.commit()

    try:
        with pytest.raises(
            ValueError,
            match="Persisted external-action operation is malformed",
        ):
            repository.get("operation-1")
    finally:
        database.close()


def test_get_accepts_unique_nested_keys_and_explicit_null_values(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "unique-action-json.sqlite"))
    repository = SQLiteExternalActionOperationRepository(database)
    payload = {
        "candidate_id": "candidate-1",
        "event_id": "event-1",
        "optional": None,
        "metadata": {"source_version": 1, "target": None},
        "evidence": [{"kind": "sandbox", "present": True}],
    }
    operation = ExternalActionOperation(
        operation_id="operation-2",
        action_type="calendar.reschedule",
        payload=payload,
    )

    try:
        repository.create(operation)
        restored = repository.get("operation-2")
        assert restored is not None
        assert dict(restored.payload) == payload
        assert restored.status is ExternalActionStatus.PREPARED
    finally:
        database.close()
