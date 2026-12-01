"""Validation and index guarantees for pointerless reschedule discovery."""

from __future__ import annotations

import pytest

from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_external_action_repository import (
    SQLiteExternalActionOperationRepository,
)


@pytest.mark.parametrize(
    ("event_id", "source_version", "action_type"),
    [
        ("", 1, "calendar.reschedule"),
        ("event-1", 0, "calendar.reschedule"),
        ("event-1", 1, "calendar.decline"),
    ],
)
def test_pointerless_calendar_lookup_rejects_invalid_identity_or_action(
    tmp_path, event_id, source_version, action_type
):
    database = SQLiteDatabase(str(tmp_path / "lookup-validation.sqlite"))
    repository = SQLiteExternalActionOperationRepository(database)
    try:
        with pytest.raises(ValueError):
            repository.find_reconciliation_required_for_event(
                event_id, source_version, action_type=action_type
            )
    finally:
        database.close()


def test_pointerless_reschedule_lookup_uses_its_partial_expression_index(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "lookup-index.sqlite"))
    repository = SQLiteExternalActionOperationRepository(database)
    statements = []
    database.connection.set_trace_callback(statements.append)
    try:
        assert repository.find_reconciliation_required_for_event(
            "event-index", 1, action_type="calendar.reschedule"
        ) == ()
        assert any(
            "action_type = 'calendar.reschedule'" in statement
            for statement in statements
        )
        plan = database.connection.execute(
            """
            EXPLAIN QUERY PLAN
            SELECT operation_id
            FROM external_action_operations
            WHERE action_type = 'calendar.reschedule'
              AND status = 'reconciliation_required'
              AND json_valid(payload_json)
              AND json_extract(payload_json, '$.event_id') = ?
              AND json_extract(payload_json, '$.event_version') = ?
            LIMIT 2
            """,
            ("event-index", 1),
        ).fetchall()
        assert any(
            "idx_external_actions_reschedule_reconciliation_event_version" in row[3]
            for row in plan
        )
    finally:
        database.close()
