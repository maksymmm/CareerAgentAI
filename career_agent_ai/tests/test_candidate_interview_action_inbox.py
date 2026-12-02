"""Owner-scoped, bounded candidate interview-action inbox regressions."""

from __future__ import annotations

from hashlib import sha256
from io import BytesIO
import json
import sqlite3

import pytest

from career_agent_ai.application.api.candidate_approval_api import CandidateApprovalWSGIApp
from career_agent_ai.application.api.candidate_sandbox_ui import candidate_sandbox_html
from career_agent_ai.application.career.autonomous_loop_models import (
    CareerLoopPhase,
    CareerLoopRequest,
    CareerLoopState,
    HumanActionEvent,
    HumanActionKind,
)
from career_agent_ai.application.runtime.composition import RuntimeCandidateApp
from career_agent_ai.application.storage.sqlite_career_loop_repository import (
    SQLiteCandidateRunStatusProjection,
    SQLiteCareerLoopRepository,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase


APPROVAL_DETAILS = {
    "event_id": "event-approval-1",
    "employer": "Sandbox GmbH",
    "event_type": "interview",
    "location": "Sandbox video room",
    "local_date": "2026-12-08",
    "local_start_time": "10:00:00",
    "local_end_date": "2026-12-08",
    "local_end_time": "11:00:00",
    "timezone": "Europe/Berlin",
    "utc_offset": "+01:00",
    "end_utc_offset": "+01:00",
    "status": "proposed",
}
RECONCILIATION_DETAILS = {
    "operation_id": "run-reconcile-1:interview-accept",
    "event_id": "event-reconcile-1",
    "employer": "Sandbox GmbH",
    "local_date": "2026-12-08",
    "local_start_time": "10:00:00",
    "timezone": "Europe/Berlin",
    "instruction": "Verify the sandbox calendar outcome.",
}


def _save_state(
    repository: SQLiteCareerLoopRepository,
    *,
    run_id: str,
    owner: str,
    phase: CareerLoopPhase,
    kind: HumanActionKind,
    details: dict,
) -> None:
    state = CareerLoopState(
        run_id=run_id,
        request=CareerLoopRequest(
            user_id=owner,
            keyword="software engineer",
            candidate_profile="Synthetic candidate profile.",
        ),
        phase=phase,
        pending_human_action=HumanActionEvent(
            kind=kind,
            title="Review this interview action",
            details=details,
        ),
    )
    repository.save(state)


def _request(app, *, path="/v1/candidate/interview-actions", query="", token="owner-token", method="GET"):
    status_headers = []
    environ = {
        "PATH_INFO": path,
        "QUERY_STRING": query,
        "REQUEST_METHOD": method,
        "HTTP_AUTHORIZATION": "" if token is None else f"Bearer {token}",
        "CONTENT_LENGTH": "0",
        "wsgi.input": BytesIO(b""),
    }
    body = b"".join(app(environ, lambda status, headers: status_headers.append((status, headers))))
    return status_headers[0], json.loads(body)


def test_projection_lists_only_owned_interview_actions_in_bounded_keyset_pages(tmp_path):
    path = tmp_path / "candidate-inbox.sqlite"
    database = SQLiteDatabase(str(path))
    repository = SQLiteCareerLoopRepository(database)
    _save_state(
        repository, run_id="run-a", owner="candidate-1",
        phase=CareerLoopPhase.INTERVIEW_APPROVAL,
        kind=HumanActionKind.APPROVE_INTERVIEW, details=APPROVAL_DETAILS,
    )
    _save_state(
        repository, run_id="run-b", owner="candidate-2",
        phase=CareerLoopPhase.INTERVIEW_APPROVAL,
        kind=HumanActionKind.APPROVE_INTERVIEW, details=APPROVAL_DETAILS,
    )
    _save_state(
        repository, run_id="run-c", owner="candidate-1",
        phase=CareerLoopPhase.INTERVIEW_RECONCILIATION,
        kind=HumanActionKind.RECONCILE_INTERVIEW_RESPONSE,
        details=RECONCILIATION_DETAILS,
    )
    _save_state(
        repository, run_id="run-d", owner="candidate-1",
        phase=CareerLoopPhase.APPLICATION_APPROVAL,
        kind=HumanActionKind.APPROVE_APPLICATION, details={"job_id": "job-1"},
    )
    database.close()

    read_database = SQLiteDatabase.open_read_only(str(path))
    try:
        projection = SQLiteCandidateRunStatusProjection(read_database)
        first = projection.list_interview_actions(user_id="candidate-1", limit=1)
        second = projection.list_interview_actions(
            user_id="candidate-1", limit=1, after=first["next_after"]
        )
    finally:
        read_database.close()

    assert first["schema_version"] == 1
    assert [item["run_id"] for item in first["items"]] == ["run-a"]
    assert first["next_after"] == "run-a"
    assert [item["run_id"] for item in second["items"]] == ["run-c"]
    assert second["next_after"] is None
    approval = first["items"][0]
    reconciliation = second["items"][0]
    assert approval["action_kind"] == "approve_interview"
    assert approval["state_version"] == 1
    assert approval["event_id"] == APPROVAL_DETAILS["event_id"]
    assert reconciliation["action_kind"] == "reconcile_interview_response"
    assert reconciliation["event_type"] is None
    assert reconciliation["location"] is None
    assert reconciliation["status"] is None
    assert "operation_id" not in reconciliation
    assert "provider_event_id" not in reconciliation
    assert "provider_event_id" not in approval


def test_projection_rejects_phase_action_mismatch_and_duplicate_json_members(tmp_path):
    path = tmp_path / "candidate-inbox-corrupt.sqlite"
    database = SQLiteDatabase(str(path))
    repository = SQLiteCareerLoopRepository(database)
    _save_state(
        repository, run_id="run-mismatch", owner="candidate-1",
        phase=CareerLoopPhase.INTERVIEW_APPROVAL,
        kind=HumanActionKind.RECONCILE_INTERVIEW_RESPONSE,
        details=RECONCILIATION_DETAILS,
    )
    database.close()

    read_database = SQLiteDatabase.open_read_only(str(path))
    try:
        with pytest.raises(ValueError, match="Persisted interview action is malformed"):
            SQLiteCandidateRunStatusProjection(read_database).list_interview_actions(
                user_id="candidate-1"
            )
    finally:
        read_database.close()

    database = SQLiteDatabase(str(path))
    database.connection.execute(
        "UPDATE autonomous_career_loops SET phase = ?, payload_json = replace("
        "payload_json, '\\"kind\\":\\"reconcile_interview_response\\"', "
        "'\\"kind\\":\\"approve_interview\\",\\"kind\\":\\"reconcile_interview_response\\"') "
        "WHERE run_id = ?",
        (CareerLoopPhase.INTERVIEW_RECONCILIATION.value, "run-mismatch"),
    )
    database.connection.commit()
    database.close()

    read_database = SQLiteDatabase.open_read_only(str(path))
    try:
        with pytest.raises(ValueError, match="Persisted interview action is malformed"):
            SQLiteCandidateRunStatusProjection(read_database).list_interview_actions(
                user_id="candidate-1"
            )
    finally:
        read_database.close()


def test_candidate_http_inbox_authenticates_owner_and_rejects_unbounded_query():
    class Inbox:
        def __init__(self):
            self.calls = []

        def list_interview_actions(self, **kwargs):
            self.calls.append(kwargs)
            return {"schema_version": 1, "items": [], "next_after": None}

    inbox = Inbox()
    app = CandidateApprovalWSGIApp(
        inbox,
        resolve_bearer=lambda token: "candidate-1" if token == "owner-token" else None,
    )
    (status, headers), body = _request(app, query="limit=2&after=run-1")
    assert status == "200 OK"
    assert ("Cache-Control", "no-store") in headers
    assert body == {"schema_version": 1, "items": [], "next_after": None}
    assert inbox.calls == [{"user_id": "candidate-1", "limit": 2, "after": "run-1"}]

    for query in (
        "limit=0", "limit=101", "limit=2&limit=3", "phase=interview_approval",
        "owner=candidate-2", "after=", "limit=true",
    ):
        (bad_status, _), _ = _request(app, query=query)
        assert bad_status == "400 Bad Request"
    assert inbox.calls == [{"user_id": "candidate-1", "limit": 2, "after": "run-1"}]
    assert _request(app, token=None)[0][0] == "401 Unauthorized"
    assert _request(app, method="POST")[0][0] == "405 Method Not Allowed"


def test_runtime_inbox_is_read_only_after_restart_and_returns_version(tmp_path):
    path = tmp_path / "runtime-inbox.sqlite"
    database = SQLiteDatabase(str(path))
    repository = SQLiteCareerLoopRepository(database)
    _save_state(
        repository, run_id="run-runtime", owner="candidate-1",
        phase=CareerLoopPhase.INTERVIEW_APPROVAL,
        kind=HumanActionKind.APPROVE_INTERVIEW, details=APPROVAL_DETAILS,
    )
    database.close()

    before = sha256(path.read_bytes()).hexdigest()
    runtime = RuntimeCandidateApp(
        database_path=str(path), jobs=(),
        resolve_bearer=lambda token: "candidate-1" if token == "owner-token" else None,
    )
    page = runtime.list_interview_actions(user_id="candidate-1")
    after = sha256(path.read_bytes()).hexdigest()
    runtime.close()

    assert page["items"][0]["run_id"] == "run-runtime"
    assert page["items"][0]["state_version"] == 1
    assert before == after


def test_candidate_ui_publishes_the_read_only_interview_inbox_contract():
    html = candidate_sandbox_html().decode("utf-8")
    assert 'id="interview-actions-title"' in html
    assert 'id="load-interview-actions"' in html
    assert 'id="interview-actions"' in html
    assert 'id="next-interview-actions"' in html
    assert "/v1/candidate/interview-actions?limit=25" in html
    assert "selectRun(item.run_id, item.state_version)" in html
    assert "provider or operation identifiers" in html
