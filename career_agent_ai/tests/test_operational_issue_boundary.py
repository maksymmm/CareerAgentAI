"""Privacy and bounded-page regressions for the authenticated operational API."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json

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
    HumanActionEvent,
    HumanActionKind,
)
from career_agent_ai.application.observability.models import (
    OperationalIssue,
    OperationalSeverity,
)
from career_agent_ai.application.storage.sqlite_career_loop_repository import (
    SQLiteCareerLoopRepository,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_operational_probe import (
    SQLiteOperationalProbe,
)


NOW = datetime(2026, 12, 2, 14, 0, tzinfo=timezone.utc)


class StaticProbe:
    """Return a fixed internal issue set for public-boundary tests."""

    def __init__(self, issues: tuple[OperationalIssue, ...]) -> None:
        self._issues = issues

    def inspect(
        self,
        *,
        now: datetime,
        stale_after_seconds: int,
    ) -> tuple[OperationalIssue, ...]:
        """Return the prepared immutable issue set for one request."""
        assert now == NOW
        assert stale_after_seconds == 3600
        return self._issues


def _call(app, *, query: str = "", token: str | None = None):
    captured = {}

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = dict(headers)

    environ = {
        "REQUEST_METHOD": "GET",
        "PATH_INFO": "/v1/operational/issues",
        "QUERY_STRING": query,
    }
    if token is not None:
        environ["HTTP_AUTHORIZATION"] = "Bearer " + token
    body = b"".join(app(environ, start_response))
    return captured, json.loads(body)


def _issues() -> tuple[OperationalIssue, ...]:
    return (
        OperationalIssue(
            issue_type="career_loop_execution_lease_expired",
            entity_id="candidate-private-run-482",
            severity=OperationalSeverity.ERROR,
            updated_at=NOW - timedelta(minutes=10),
            details={
                "phase": "interview_accept",
                "execution_lease_state": "expired",
                "candidate_id": "candidate-private-482",
                "error": "provider_submission_id=private-provider-991",
            },
        ),
        OperationalIssue(
            issue_type="external_action_reconciliation_required",
            entity_id="provider-private-operation-731",
            severity=OperationalSeverity.ERROR,
            updated_at=NOW - timedelta(minutes=5),
            details={
                "status": "reconciliation_required",
                "provider_event_id": "private-event-42",
                "error": "private provider response",
            },
        ),
        OperationalIssue(
            issue_type="career_loop_stuck",
            entity_id="candidate-private-run-999",
            severity=OperationalSeverity.WARNING,
            updated_at=NOW - timedelta(hours=2),
            details={
                "phase": "application_submit",
                "execution_lease_state": "unclaimed",
            },
        ),
    )


def test_operational_api_hides_durable_ids_and_private_details():
    token = "operator-secret-token-" + "x" * 24
    app = OperationalWSGIApp(
        OperationalApiService(StaticProbe(_issues()), clock=lambda: NOW),
        bearer_token=token,
    )

    meta, payload = _call(app, query="stale_after_seconds=3600&limit=200", token=token)

    assert meta["status"] == "200 OK"
    assert meta["headers"]["Cache-Control"] == "no-store"
    assert payload["issue_count"] == 3
    assert payload["has_more"] is False
    assert payload["next_offset"] is None
    assert len(payload["issues"]) == 3
    encoded = json.dumps(payload)
    for private_value in (
        "candidate-private-run-482",
        "candidate-private-482",
        "provider-private-operation-731",
        "private-event-42",
        "private-provider-991",
        "private provider response",
    ):
        assert private_value not in encoded
    for issue in payload["issues"]:
        assert set(issue) == {
            "issue_ref",
            "issue_type",
            "severity",
            "updated_at",
            "details",
        }
        assert issue["issue_ref"].startswith("oi_")
        assert len(issue["issue_ref"]) == 27
        assert "entity_id" not in issue
        assert set(issue["details"]).issubset(
            {"status", "phase", "execution_lease_state"}
        )


def test_operational_issue_references_are_stable_per_token_and_token_bound():
    issues = _issues()
    token = "operator-secret-token-" + "x" * 24
    app = OperationalWSGIApp(
        OperationalApiService(StaticProbe(issues), clock=lambda: NOW),
        bearer_token=token,
    )
    first = _call(app, query="limit=1", token=token)[1]["issues"][0]["issue_ref"]
    repeated = _call(app, query="limit=1", token=token)[1]["issues"][0]["issue_ref"]
    assert repeated == first

    other_token = "different-operator-secret-" + "y" * 24
    other_app = OperationalWSGIApp(
        OperationalApiService(StaticProbe(issues), clock=lambda: NOW),
        bearer_token=other_token,
    )
    other = _call(other_app, query="limit=1", token=other_token)[1]
    assert other["issues"][0]["issue_ref"] != first


def test_operational_issue_pages_are_bounded_and_expose_next_offset():
    token = "operator-secret-token-" + "x" * 24
    app = OperationalWSGIApp(
        OperationalApiService(StaticProbe(_issues()), clock=lambda: NOW),
        bearer_token=token,
    )

    first_meta, first = _call(app, query="limit=2&offset=0", token=token)
    second_meta, second = _call(app, query="limit=2&offset=2", token=token)

    assert first_meta["status"] == second_meta["status"] == "200 OK"
    assert first["issue_count"] == second["issue_count"] == 3
    assert len(first["issues"]) == 2
    assert first["has_more"] is True
    assert first["next_offset"] == 2
    assert len(second["issues"]) == 1
    assert second["has_more"] is False
    assert second["next_offset"] is None
    assert second["issues"][0]["issue_ref"] not in {
        issue["issue_ref"] for issue in first["issues"]
    }


@pytest.mark.parametrize(
    "query",
    [
        "limit=0",
        "limit=201",
        "limit=not-an-integer",
        "limit=1&limit=2",
        "offset=-1",
        "offset=10001",
        "offset=nope",
        "offset=0&offset=1",
    ],
)
def test_operational_api_rejects_unbounded_or_ambiguous_pagination(query):
    token = "operator-secret-token-" + "x" * 24
    app = OperationalWSGIApp(
        OperationalApiService(StaticProbe(_issues()), clock=lambda: NOW),
        bearer_token=token,
    )
    meta, payload = _call(app, query=query, token=token)
    assert meta["status"] == "400 Bad Request"
    assert payload["error"] == "invalid_request"


def test_operational_openapi_describes_private_bounded_issue_contract():
    spec = openapi_document()
    operation = spec["paths"]["/v1/operational/issues"]["get"]
    parameters = {item["name"]: item for item in operation["parameters"]}
    assert parameters["limit"]["schema"] == {
        "type": "integer",
        "minimum": 1,
        "maximum": 200,
        "default": 100,
    }
    assert parameters["offset"]["schema"]["maximum"] == 10000
    schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
    assert set(schema["required"]) == {
        "generated_at",
        "issue_count",
        "has_more",
        "next_offset",
        "issues",
    }
    issue = schema["properties"]["issues"]["items"]
    assert "issue_ref" in issue["required"]
    assert "entity_id" not in issue["properties"]
    assert issue["properties"]["details"]["additionalProperties"] is False


def test_operational_probe_classifies_expired_and_malformed_candidate_leases(tmp_path):
    path = str(tmp_path / "operational-leases.sqlite")
    database = SQLiteDatabase(path)
    repository = SQLiteCareerLoopRepository(database)
    old = NOW - timedelta(hours=2)
    request = CareerLoopRequest(
        user_id="candidate-private",
        keyword="logistics",
        candidate_profile="Experienced logistics professional.",
    )
    for run_id in ("expired-run", "malformed-run", "active-run"):
        repository.save(
            CareerLoopState(
                run_id=run_id,
                request=request,
                phase=CareerLoopPhase.APPLICATION_SUBMIT,
                created_at=old,
                updated_at=old,
            )
        )
    repository.save(
        CareerLoopState(
            run_id="expired-pending-run",
            request=request,
            phase=CareerLoopPhase.INTERVIEW_APPROVAL,
            pending_human_action=HumanActionEvent(
                kind=HumanActionKind.APPROVE_INTERVIEW,
                title="Approve interview response",
                details={"event_id": "private-event"},
            ),
            created_at=old,
            updated_at=old,
        )
    )
    database.connection.execute(
        "UPDATE autonomous_career_loops SET execution_claim_owner = ?, "
        "execution_claim_expires_at = ?, updated_at = ? WHERE run_id = ?",
        (
            "worker-expired",
            (NOW - timedelta(minutes=1)).isoformat(),
            (NOW - timedelta(minutes=10)).isoformat(),
            "expired-run",
        ),
    )
    database.connection.execute(
        "UPDATE autonomous_career_loops SET execution_claim_owner = ?, "
        "execution_claim_expires_at = ?, updated_at = ? WHERE run_id = ?",
        (
            "worker-malformed",
            "not-a-timestamp",
            (NOW - timedelta(minutes=10)).isoformat(),
            "malformed-run",
        ),
    )
    database.connection.execute(
        "UPDATE autonomous_career_loops SET execution_claim_owner = ?, "
        "execution_claim_expires_at = ? WHERE run_id = ?",
        ("worker-active", (NOW + timedelta(minutes=5)).isoformat(), "active-run"),
    )
    database.connection.execute(
        "UPDATE autonomous_career_loops SET execution_claim_owner = ?, "
        "execution_claim_expires_at = ?, updated_at = ? WHERE run_id = ?",
        (
            "worker-pending",
            (NOW - timedelta(minutes=1)).isoformat(),
            (NOW - timedelta(minutes=10)).isoformat(),
            "expired-pending-run",
        ),
    )
    database.connection.commit()

    issues = SQLiteOperationalProbe(database).inspect(
        now=NOW,
        stale_after_seconds=3600,
    )
    by_id = {issue.entity_id: issue for issue in issues}

    assert by_id["expired-run"].issue_type == "career_loop_execution_lease_expired"
    assert by_id["expired-run"].severity == OperationalSeverity.ERROR
    assert by_id["expired-run"].details["execution_lease_state"] == "expired"
    assert by_id["malformed-run"].issue_type == "career_loop_execution_lease_malformed"
    assert by_id["malformed-run"].details["execution_lease_state"] == "malformed"
    assert by_id["expired-pending-run"].issue_type == "career_loop_execution_lease_expired"
    assert by_id["expired-pending-run"].details["phase"] == "interview_approval"
    assert "active-run" not in by_id
    database.close()
