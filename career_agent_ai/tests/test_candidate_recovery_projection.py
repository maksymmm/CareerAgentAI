from __future__ import annotations

import json
from datetime import datetime

import pytest

from career_agent_ai.application.career.autonomous_loop_models import (
    CareerLoopPhase,
    HumanActionKind,
)
from career_agent_ai.application.storage.sqlite_career_loop_repository import (
    SQLiteCandidateRunStatusProjection,
    SQLiteCareerLoopRepository,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase


_RECOVERY_KINDS = {
    CareerLoopPhase.APPLICATION_RECONCILIATION: HumanActionKind.RECONCILE_APPLICATION_SUBMISSION,
    CareerLoopPhase.MESSAGE_RECONCILIATION: HumanActionKind.RECONCILE_MESSAGE_DELIVERY,
    CareerLoopPhase.INTERVIEW_RECONCILIATION: HumanActionKind.RECONCILE_INTERVIEW_RESPONSE,
}


def _seed_run(
    database: SQLiteDatabase,
    *,
    run_id: str,
    owner: str,
    phase: CareerLoopPhase,
    kind: HumanActionKind | None = None,
    payload_json: str | None = None,
    updated_at: str = "2026-11-28T19:00:00+00:00",
) -> None:
    action_kind = kind or _RECOVERY_KINDS[phase]
    payload = {
        "run_id": run_id,
        "version": 7,
        "phase": phase.value,
        "pending_human_action": {
            "kind": action_kind.value,
            "title": "Reconcile provider outcome",
            "details": {
                "operation_id": f"{run_id}:private-operation",
                "provider_submission_id": "private-provider-id",
            },
        },
        "last_error": "private error text",
    }
    database.connection.execute(
        """
        INSERT INTO autonomous_career_loops (
            run_id, owner_user_id, phase, payload_json, updated_at, version
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            owner,
            phase.value,
            json.dumps(payload) if payload_json is None else payload_json,
            updated_at,
            7,
        ),
    )
    database.connection.commit()


def _projection(database_path: str) -> tuple[SQLiteDatabase, SQLiteCandidateRunStatusProjection]:
    database = SQLiteDatabase.open_read_only(database_path)
    return database, SQLiteCandidateRunStatusProjection(database)


def test_recovery_page_is_owner_scoped_bounded_and_restart_safe(tmp_path):
    path = tmp_path / "candidate-recoveries.sqlite"
    database = SQLiteDatabase(str(path))
    SQLiteCareerLoopRepository(database)
    _seed_run(
        database,
        run_id="run-a",
        owner="candidate-1",
        phase=CareerLoopPhase.APPLICATION_RECONCILIATION,
    )
    _seed_run(
        database,
        run_id="run-b",
        owner="candidate-1",
        phase=CareerLoopPhase.MESSAGE_RECONCILIATION,
    )
    _seed_run(
        database,
        run_id="run-c",
        owner="candidate-1",
        phase=CareerLoopPhase.INTERVIEW_RECONCILIATION,
    )
    # A foreign corrupt payload must never be decoded by this owner's projection.
    _seed_run(
        database,
        run_id="run-foreign",
        owner="candidate-2",
        phase=CareerLoopPhase.APPLICATION_RECONCILIATION,
        payload_json="{malformed foreign payload",
    )
    database.close()
    baseline = path.read_bytes()

    database, projection = _projection(str(path))
    try:
        first = projection.list_recovery_page(user_id="candidate-1", limit=2)
        second = projection.list_recovery_page(
            user_id="candidate-1", limit=2, after=first["next_after"]
        )
    finally:
        database.close()

    assert [item["run_id"] for item in first["items"]] == ["run-a", "run-b"]
    assert first["next_after"] == "run-b"
    assert [item["run_id"] for item in second["items"]] == ["run-c"]
    assert second["next_after"] is None
    assert first["schema_version"] == second["schema_version"] == 1
    assert first["items"][0] == {
        "run_id": "run-a",
        "state_version": 7,
        "phase": "application_reconciliation",
        "action_kind": "reconcile_application_submission",
        "updated_at": "2026-11-28T19:00:00+00:00",
    }
    serialized = json.dumps(first) + json.dumps(second)
    assert "private-operation" not in serialized
    assert "private-provider-id" not in serialized
    assert "private error text" not in serialized
    assert path.read_bytes() == baseline


@pytest.mark.parametrize("limit", [True, 0, -1, 101, 1.0, "2"])
def test_recovery_page_rejects_invalid_limits(tmp_path, limit):
    path = tmp_path / "invalid-limit.sqlite"
    database = SQLiteDatabase(str(path))
    SQLiteCareerLoopRepository(database)
    database.close()
    database, projection = _projection(str(path))
    try:
        with pytest.raises(ValueError, match="limit"):
            projection.list_recovery_page(user_id="candidate-1", limit=limit)
    finally:
        database.close()


@pytest.mark.parametrize("cursor", ["", " padded", "padded ", "../foreign", "x" * 201])
def test_recovery_page_rejects_noncanonical_cursors(tmp_path, cursor):
    path = tmp_path / "invalid-cursor.sqlite"
    database = SQLiteDatabase(str(path))
    SQLiteCareerLoopRepository(database)
    database.close()
    database, projection = _projection(str(path))
    try:
        with pytest.raises(ValueError):
            projection.list_recovery_page(user_id="candidate-1", after=cursor)
    finally:
        database.close()


def test_recovery_page_fails_closed_for_malformed_owned_action(tmp_path):
    path = tmp_path / "malformed-owned.sqlite"
    database = SQLiteDatabase(str(path))
    SQLiteCareerLoopRepository(database)
    _seed_run(
        database,
        run_id="run-bad",
        owner="candidate-1",
        phase=CareerLoopPhase.APPLICATION_RECONCILIATION,
        kind=HumanActionKind.RECONCILE_MESSAGE_DELIVERY,
    )
    database.close()
    database, projection = _projection(str(path))
    try:
        with pytest.raises(ValueError, match="Persisted candidate recovery snapshot"):
            projection.list_recovery_page(user_id="candidate-1")
    finally:
        database.close()


def test_recovery_page_rejects_naive_timestamps(tmp_path):
    path = tmp_path / "malformed-snapshot.sqlite"
    database = SQLiteDatabase(str(path))
    SQLiteCareerLoopRepository(database)
    _seed_run(
        database,
        run_id="run-naive",
        owner="candidate-1",
        phase=CareerLoopPhase.MESSAGE_RECONCILIATION,
        updated_at=datetime(2026, 11, 28).isoformat(),
    )
    database.close()
    database, projection = _projection(str(path))
    try:
        with pytest.raises(ValueError, match="Persisted candidate recovery snapshot"):
            projection.list_recovery_page(user_id="candidate-1")
    finally:
        database.close()


@pytest.mark.parametrize("payload_version", [8, True, 7.0])
def test_recovery_page_rejects_payload_version_mismatch(tmp_path, payload_version):
    path = tmp_path / "version-mismatch.sqlite"
    database = SQLiteDatabase(str(path))
    SQLiteCareerLoopRepository(database)
    payload = {
        "run_id": "run-version",
        "version": payload_version,
        "phase": CareerLoopPhase.APPLICATION_RECONCILIATION.value,
        "pending_human_action": {
            "kind": HumanActionKind.RECONCILE_APPLICATION_SUBMISSION.value,
            "title": "Reconcile provider outcome",
            "details": {"operation_id": "run-version:operation"},
        },
    }
    database.connection.execute(
        """
        INSERT INTO autonomous_career_loops (
            run_id, owner_user_id, phase, payload_json, updated_at, version
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            "run-version",
            "candidate-1",
            CareerLoopPhase.APPLICATION_RECONCILIATION.value,
            json.dumps(payload),
            "2026-11-28T19:00:00+00:00",
            7,
        ),
    )
    database.connection.commit()
    database.close()
    database, projection = _projection(str(path))
    try:
        with pytest.raises(ValueError, match="Persisted candidate recovery snapshot"):
            projection.list_recovery_page(user_id="candidate-1")
    finally:
        database.close()


def test_recovery_queries_use_owner_phase_keyset_index(tmp_path):
    path = tmp_path / "recovery-index.sqlite"
    database = SQLiteDatabase(str(path))
    SQLiteCareerLoopRepository(database)
    try:
        for phase in _RECOVERY_KINDS:
            plan = database.connection.execute(
                """
                EXPLAIN QUERY PLAN
                SELECT run_id, owner_user_id, phase, payload_json, version, updated_at
                FROM autonomous_career_loops
                WHERE owner_user_id = ? AND phase = ? AND run_id > ?
                ORDER BY run_id
                LIMIT ?
                """,
                ("candidate-1", phase.value, "", 26),
            ).fetchall()
            assert any("idx_autonomous_loop_owner_phase" in row[3] for row in plan)
    finally:
        database.close()
