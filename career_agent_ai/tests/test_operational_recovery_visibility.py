"""Bounded, privacy-preserving operational recovery visibility regressions."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re

import pytest

from career_agent_ai.application.api.operational_api import (
    OperationalApiService,
    OperationalWSGIApp,
    openapi_document,
)
from career_agent_ai.application.career.autonomous_loop_models import (
    CareerLoopPhase,
    CareerLoopRequest,
    CareerLoopState,
)
from career_agent_ai.application.external_actions import (
    ExternalActionOperation,
    ExternalActionStatus,
)
from career_agent_ai.application.storage.sqlite_career_loop_repository import (
    SQLiteCareerLoopRepository,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_external_action_repository import (
    SQLiteExternalActionOperationRepository,
)
from career_agent_ai.application.storage.sqlite_operational_probe import (
    SQLiteOperationalProbe,
)


TOKEN = "operational-recovery-test-token-" + ("x" * 24)
IDENTITY_KEY = TOKEN.encode("ascii")


def _add_loop(
    database: SQLiteDatabase,
    *,
    run_id: str,
    owner_id: str,
    updated_at: datetime,
    claim_owner: str | None = None,
    claim_expires_at: datetime | None = None,
) -> None:
    state = CareerLoopState(
        run_id=run_id,
        request=CareerLoopRequest(
            user_id=owner_id,
            keyword="logistics",
            candidate_profile="Experienced logistics professional.",
        ),
        phase=CareerLoopPhase.INTERVIEW_ACCEPT,
        created_at=updated_at,
        updated_at=updated_at,
    )
    SQLiteCareerLoopRepository(database).save(state)
    if claim_owner is not None or claim_expires_at is not None:
        database.connection.execute(
            """
            UPDATE autonomous_career_loops
            SET execution_claim_owner = ?, execution_claim_expires_at = ?
            WHERE run_id = ?
            """,
            (
                claim_owner,
                None if claim_expires_at is None else claim_expires_at.isoformat(),
                run_id,
            ),
        )
        database.connection.commit()


def _add_reconciliation_operation(
    database: SQLiteDatabase,
    *,
    operation_id: str,
    error: str,
    created_at: datetime,
) -> None:
    repository = SQLiteExternalActionOperationRepository(database)
    repository.create(
        ExternalActionOperation(
            operation_id=operation_id,
            action_type="application.submit",
            payload={"candidate_id": "candidate-private-identifier"},
            created_at=created_at,
            updated_at=created_at,
        )
    )
    repository.transition(
        operation_id,
        ExternalActionStatus.PREPARED,
        ExternalActionStatus.IN_PROGRESS,
    )
    repository.transition(
        operation_id,
        ExternalActionStatus.IN_PROGRESS,
        ExternalActionStatus.RECONCILIATION_REQUIRED,
        error=error,
    )


def _wsgi_call(
    app: OperationalWSGIApp,
    *,
    token: str = TOKEN,
) -> tuple[str, dict[str, str], dict[str, object], bytes]:
    captured: list[tuple[str, list[tuple[str, str]]]] = []

    def start_response(status: str, headers: list[tuple[str, str]]) -> None:
        captured.append((status, headers))

    body = b"".join(
        app(
            {
                "REQUEST_METHOD": "GET",
                "PATH_INFO": "/v1/operational/issues",
                "QUERY_STRING": "stale_after_seconds=60",
                "HTTP_AUTHORIZATION": "Bearer " + token,
            },
            start_response,
        )
    )
    status, headers = captured[0]
    return status, dict(headers), json.loads(body), body


def test_operational_api_exposes_expired_leases_without_private_identifiers() -> None:
    now = datetime.now(timezone.utc)
    old = now - timedelta(hours=2)
    database = SQLiteDatabase()
    try:
        _add_loop(
            database,
            run_id="candidate-private-run-482",
            owner_id="candidate-private-owner-482",
            updated_at=old,
            claim_owner="private-worker-identifier",
            claim_expires_at=now - timedelta(minutes=5),
        )
        _add_reconciliation_operation(
            database,
            operation_id="provider-private-operation-482",
            error="provider_reference=private-provider-reference",
            created_at=old,
        )
        action_repository = SQLiteExternalActionOperationRepository(database)
        action_repository.create(
            ExternalActionOperation(
                operation_id="external-private-operation-482",
                action_type="calendar.accept",
                payload={"candidate_id": "candidate-private-identifier"},
                created_at=old,
                updated_at=old,
            )
        )
        database.connection.execute(
            """
            UPDATE external_action_operations
            SET status = 'in_progress', execution_owner = ?,
                execution_lease_expires_at = ?, execution_fence = ?,
                updated_at = ?
            WHERE operation_id = ?
            """,
            (
                "private-external-worker-482",
                (now - timedelta(minutes=3)).isoformat(),
                9,
                (now - timedelta(minutes=4)).isoformat(),
                "external-private-operation-482",
            ),
        )
        database.connection.commit()

        probe = SQLiteOperationalProbe(database)
        service = OperationalApiService(
            probe,
            clock=lambda: now,
            identity_key=IDENTITY_KEY,
        )
        app = OperationalWSGIApp(service, bearer_token=TOKEN)

        status, headers, payload, body = _wsgi_call(app)
        assert status == "200 OK"
        assert headers["Cache-Control"] == "no-store"
        assert payload["truncated"] is False
        assert len(payload["issues"]) == 3

        issues = payload["issues"]
        assert {item["issue_type"] for item in issues} == {
            "candidate_execution_lease_expired",
            "external_action_reconciliation_required",
            "external_action_execution_lease_expired",
        }
        for item in issues:
            assert re.fullmatch(
                r"[a-z0-9_]+:[0-9a-f]{24}", item["entity_id"]
            )
            assert "age_seconds" in item["details"]
            assert "error" not in item["details"]

        lease_issue = next(
            item
            for item in issues
            if item["issue_type"] == "candidate_execution_lease_expired"
        )
        assert lease_issue["severity"] == "error"
        assert lease_issue["details"]["phase"] == "interview_accept"
        assert lease_issue["details"]["lease_state"] == "expired"
        assert lease_issue["details"]["lease_expires_at"] == (
            now - timedelta(minutes=5)
        ).isoformat()

        action_issue = next(
            item
            for item in issues
            if item["issue_type"] == "external_action_reconciliation_required"
        )
        assert action_issue["details"]["action_type"] == "application.submit"
        assert action_issue["details"]["status"] == "reconciliation_required"
        assert action_issue["details"]["error_present"] is True

        external_lease_issue = next(
            item
            for item in issues
            if item["issue_type"] == "external_action_execution_lease_expired"
        )
        assert external_lease_issue["details"]["action_type"] == "calendar.accept"
        assert external_lease_issue["details"]["status"] == "in_progress"
        assert external_lease_issue["details"]["lease_state"] == "expired"
        assert external_lease_issue["details"]["lease_expires_at"] == (
            now - timedelta(minutes=3)
        ).isoformat()
        assert "execution_owner" not in external_lease_issue["details"]
        assert "execution_fence" not in external_lease_issue["details"]

        for private_value in (
            "candidate-private-run-482",
            "candidate-private-owner-482",
            "private-worker-identifier",
            "provider-private-operation-482",
            "private-provider-reference",
            "candidate-private-identifier",
            "external-private-operation-482",
            "private-external-worker-482",
        ):
            assert private_value.encode("utf-8") not in body

        repeated_status, _, repeated, _ = _wsgi_call(app)
        assert repeated_status == "200 OK"
        assert [
            item["entity_id"] for item in repeated["issues"]
        ] == [item["entity_id"] for item in issues]

        other_service = OperationalApiService(
            probe,
            clock=lambda: now,
            identity_key=b"z" * 32,
        )
        other = other_service.issues(stale_after_seconds=60)
        assert {
            item["entity_id"] for item in other["issues"]
        }.isdisjoint({item["entity_id"] for item in issues})
    finally:
        database.close()


def test_expired_execution_lease_is_distinct_and_live_lease_is_not_reported() -> None:
    now = datetime.now(timezone.utc)
    old = now - timedelta(hours=2)
    database = SQLiteDatabase()
    try:
        _add_loop(
            database,
            run_id="expired-run",
            owner_id="candidate-expired",
            updated_at=old,
            claim_owner="expired-worker",
            claim_expires_at=now - timedelta(seconds=1),
        )
        _add_loop(
            database,
            run_id="missing-expiry-run",
            owner_id="candidate-missing-expiry",
            updated_at=old,
            claim_owner="worker-without-expiry",
        )
        _add_loop(
            database,
            run_id="live-run",
            owner_id="candidate-live",
            updated_at=old,
            claim_owner="live-worker",
            claim_expires_at=now + timedelta(minutes=5),
        )

        issues = SQLiteOperationalProbe(database).inspect(
            now=now,
            stale_after_seconds=60,
        )

        by_id = {issue.entity_id: issue for issue in issues}
        assert set(by_id) == {"expired-run", "missing-expiry-run"}
        assert by_id["expired-run"].issue_type == "candidate_execution_lease_expired"
        assert by_id["expired-run"].details["lease_state"] == "expired"
        assert by_id["missing-expiry-run"].issue_type == "candidate_execution_lease_expired"
        assert by_id["missing-expiry-run"].details["lease_state"] == "missing_expiry"
    finally:
        database.close()


def test_operational_probe_bounds_database_reads_and_reports_truncation() -> None:
    now = datetime.now(timezone.utc)
    old = now - timedelta(hours=2)
    database = SQLiteDatabase()
    try:
        for index in range(6):
            _add_reconciliation_operation(
                database,
                operation_id=f"private-operation-{index:02d}",
                error="synthetic provider timeout",
                created_at=old,
            )

        before = database.connection.execute(
            "SELECT COUNT(*) FROM external_action_operations"
        ).fetchone()[0]
        statements: list[str] = []
        database.connection.set_trace_callback(statements.append)
        probe = SQLiteOperationalProbe(database)
        service = OperationalApiService(
            probe,
            clock=lambda: now,
            identity_key=IDENTITY_KEY,
        )
        payload = service.issues(stale_after_seconds=60, limit=2)
        database.connection.set_trace_callback(None)

        assert payload["truncated"] is True
        assert len(payload["issues"]) == 2
        assert all(
            item["issue_type"] == "external_action_reconciliation_required"
            for item in payload["issues"]
        )
        assert any("LIMIT 3" in statement.upper() for statement in statements)
        after = database.connection.execute(
            "SELECT COUNT(*) FROM external_action_operations"
        ).fetchone()[0]
        assert after == before == 6
        assert not any(
            statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))
            for statement in statements
        )
    finally:
        database.close()


@pytest.mark.parametrize("limit", [0, -1, True, 501, 1.5])
def test_operational_api_rejects_unbounded_or_invalid_limits(limit) -> None:
    database = SQLiteDatabase()
    try:
        with pytest.raises(ValueError, match="limit"):
            OperationalApiService(SQLiteOperationalProbe(database)).issues(
                stale_after_seconds=60, limit=limit
            )
    finally:
        database.close()


@pytest.mark.parametrize("identity_key", [b"short", b"x" * 4097])
def test_operational_api_requires_a_bounded_opaque_reference_key(identity_key) -> None:
    database = SQLiteDatabase()
    try:
        with pytest.raises(ValueError, match="identity_key"):
            OperationalApiService(
                SQLiteOperationalProbe(database),
                identity_key=identity_key,
            )
    finally:
        database.close()


def test_operational_openapi_documents_opaque_bounded_recovery_issues() -> None:
    response_schema = openapi_document()["paths"][
        "/v1/operational/issues"
    ]["get"]["responses"]["200"]["content"]["application/json"]["schema"]

    assert response_schema["properties"]["truncated"] == {"type": "boolean"}
    assert response_schema["properties"]["issues"]["maxItems"] == 500
    issue_schema = response_schema["properties"]["issues"]["items"]
    assert issue_schema["properties"]["entity_id"]["pattern"] == (
        "^[a-z0-9_]+:[0-9a-f]{24}$"
    )
    assert issue_schema["properties"]["details"]["additionalProperties"] is False
    assert "error" not in issue_schema["properties"]["details"]["properties"]


def test_ci_keeps_the_independent_coverage_threshold() -> None:
    workflow = (
        Path(__file__).resolve().parents[2]
        / ".github"
        / "workflows"
        / "ci.yml"
    ).read_text(encoding="utf-8")

    assert "name: Run test suite with coverage threshold" in workflow
    assert "name: Independently enforce rounded coverage threshold" in workflow
    assert "if: always() && !cancelled()" in workflow
    assert "python -m coverage report --precision=2 --fail-under=90" in workflow
    assert workflow.index("Run test suite with coverage threshold") < workflow.index(
        "Independently enforce rounded coverage threshold"
    )


def test_stale_detection_normalizes_non_utc_sqlite_timestamps() -> None:
    now = datetime(2026, 11, 30, 11, 30, tzinfo=timezone.utc)
    old_local = datetime(
        2026, 11, 30, 12, 0, tzinfo=timezone(timedelta(hours=2))
    )
    database = SQLiteDatabase()
    try:
        repository = SQLiteExternalActionOperationRepository(database)
        repository.create(
            ExternalActionOperation(
                operation_id="offset-stale-operation",
                action_type="application.submit",
                payload={},
                created_at=old_local,
                updated_at=old_local,
            )
        )
        database.connection.execute(
            """
            UPDATE external_action_operations
            SET status = 'in_progress', updated_at = ?
            WHERE operation_id = ?
            """,
            (old_local.isoformat(), "offset-stale-operation"),
        )
        database.connection.commit()
        _add_loop(
            database,
            run_id="offset-stale-loop",
            owner_id="offset-candidate",
            updated_at=old_local,
        )

        issues = SQLiteOperationalProbe(database).inspect(
            now=now,
            stale_after_seconds=3600,
        )

        assert {issue.issue_type for issue in issues} == {
            "external_action_stuck_in_progress",
            "career_loop_stuck",
        }
        assert all(issue.updated_at == old_local.astimezone(timezone.utc) for issue in issues)
    finally:
        database.close()


@pytest.mark.parametrize("entity_kind", ["external_action", "candidate_loop"])
def test_probe_fails_closed_on_malformed_stale_timestamps(entity_kind) -> None:
    now = datetime.now(timezone.utc)
    old = now - timedelta(hours=2)
    database = SQLiteDatabase()
    try:
        if entity_kind == "external_action":
            repository = SQLiteExternalActionOperationRepository(database)
            repository.create(
                ExternalActionOperation(
                    operation_id="malformed-timestamp-operation",
                    action_type="application.submit",
                    payload={},
                    created_at=old,
                    updated_at=old,
                )
            )
            database.connection.execute(
                """
                UPDATE external_action_operations
                SET status = 'in_progress', updated_at = 'not-a-date'
                WHERE operation_id = ?
                """,
                ("malformed-timestamp-operation",),
            )
        else:
            _add_loop(
                database,
                run_id="malformed-timestamp-loop",
                owner_id="candidate-malformed",
                updated_at=old,
            )
            database.connection.execute(
                """
                UPDATE autonomous_career_loops
                SET updated_at = 'not-a-date'
                WHERE run_id = ?
                """,
                ("malformed-timestamp-loop",),
            )
        database.connection.commit()

        with pytest.raises(ValueError, match="timestamp is malformed"):
            SQLiteOperationalProbe(database).inspect(
                now=now,
                stale_after_seconds=60,
            )
    finally:
        database.close()
