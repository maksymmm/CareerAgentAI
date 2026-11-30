from __future__ import annotations

import json
from io import BytesIO

import pytest

from career_agent_ai.application.api.candidate_approval_api import (
    candidate_approval_openapi_document,
)
from career_agent_ai.application.external_actions.external_action_operation import (
    ExternalActionOperation,
    ExternalActionStatus,
)
from career_agent_ai.application.jobs.candidate_employer_withdrawal_identity import (
    candidate_employer_withdrawal_operation_id,
)
from career_agent_ai.application.runtime.composition import RuntimeCandidateApp
from career_agent_ai.application.storage.sqlite_candidate_withdrawal_recovery import (
    CandidateWithdrawalRecoveryCursorStaleError,
    SQLiteCandidateWithdrawalRecoveryProjection,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_external_action_repository import (
    SQLiteExternalActionOperationRepository,
)
from career_agent_ai.application.storage.sqlite_job_application_repository import (
    SQLiteJobApplicationRepository,
)


_TIMESTAMP = "2026-11-29T12:00:00+00:00"


def _seed_schema(path):
    database = SQLiteDatabase(str(path))
    SQLiteJobApplicationRepository(database)
    operations = SQLiteExternalActionOperationRepository(database)
    return database, operations


def _seed_application(
    database, application_id, owner="candidate-1", status="applied", *,
    submission_operations=None,
):
    database.connection.execute(
        """
        INSERT INTO job_applications (
            application_id, user_id, job_id, company_id, status, created_at,
            updated_at, version, serialization_version, job_title, job_skills_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            application_id, owner, "job-" + application_id, "Sandbox GmbH",
            status, _TIMESTAMP, _TIMESTAMP, 2, 1, "Platform Engineer", "[]",
        ),
    )
    database.connection.commit()
    if submission_operations is not None:
        submission_operation_id = "submission:" + application_id
        provider_submission_id = "provider-submission:" + application_id
        submission_operations.create(ExternalActionOperation(
            operation_id=submission_operation_id,
            action_type="application.submit",
            payload={"application_id": application_id},
        ))
        submission_operations.transition(
            submission_operation_id, ExternalActionStatus.PREPARED,
            ExternalActionStatus.IN_PROGRESS,
        )
        submission_operations.transition(
            submission_operation_id, ExternalActionStatus.IN_PROGRESS,
            ExternalActionStatus.SUCCEEDED,
            result={"provider_submission_id": provider_submission_id},
        )
        database.connection.execute(
            "INSERT INTO application_external_actions (application_id, operation_id) VALUES (?, ?)",
            (application_id, submission_operation_id),
        )
        database.connection.commit()


def _seed_operation(operations, owner, application_id, status="in_progress", *,
                    payload_override=None, result_override=None):
    operation_id = candidate_employer_withdrawal_operation_id(owner, application_id)
    provider_submission_id = "provider-submission:" + application_id
    payload = payload_override or {
        "application_id": application_id,
        "provider_submission_id": provider_submission_id,
    }
    operation = ExternalActionOperation(
        operation_id=operation_id,
        action_type="application.withdraw",
        payload=payload,
    )
    operations.create(operation)
    if status == "prepared":
        return operation_id
    operations.transition(
        operation_id, ExternalActionStatus.PREPARED, ExternalActionStatus.IN_PROGRESS
    )
    if status == "in_progress":
        return operation_id
    if status == "failed":
        operations.transition(
            operation_id, ExternalActionStatus.IN_PROGRESS, ExternalActionStatus.FAILED,
            error="confirmed no effect",
        )
    elif status == "reconciliation_required":
        operations.transition(
            operation_id, ExternalActionStatus.IN_PROGRESS,
            ExternalActionStatus.RECONCILIATION_REQUIRED, error="ambiguous outcome",
        )
    elif status == "succeeded":
        result = result_override or {
            "application_id": application_id,
            "provider_submission_id": provider_submission_id,
            "provider_withdrawal_id": "sandbox-withdrawal:" + application_id,
        }
        operations.transition(
            operation_id, ExternalActionStatus.IN_PROGRESS, ExternalActionStatus.SUCCEEDED,
            result=result,
        )
    else:
        raise AssertionError(status)
    return operation_id


def _insert_raw_operation(database, operation_id, payload_json, *, status="in_progress"):
    database.connection.execute(
        """
        INSERT INTO external_action_operations (
            operation_id, action_type, payload_json, status, result_json,
            error, created_at, updated_at
        ) VALUES (?, 'application.withdraw', ?, ?, NULL, NULL, ?, ?)
        """,
        (operation_id, payload_json, status, _TIMESTAMP, _TIMESTAMP),
    )
    database.connection.commit()


def _request(app, *, path="/v1/candidate/withdrawal-recoveries", method="GET",
             query="", token="valid"):
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "QUERY_STRING": query,
        "CONTENT_LENGTH": "0",
        "wsgi.input": BytesIO(b""),
    }
    if token is not None:
        environ["HTTP_AUTHORIZATION"] = "Bearer " + token
    captured = []
    body = b"".join(app(environ, lambda status, headers: captured.append((status, headers))))
    status, headers = captured[0]
    return status, dict(headers), json.loads(body)


def _projection(path):
    return SQLiteCandidateWithdrawalRecoveryProjection(str(path))

 
def test_revision_trigger_installer_reserves_writer_before_catalog_read(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "revision-schema-lock.sqlite"))
    statements = []
    database.connection.set_trace_callback(statements.append)
    try:
        SQLiteJobApplicationRepository(database)
        normalized = [statement.strip().upper() for statement in statements]
        catalog_reads = [
            index for index, statement in enumerate(normalized)
            if "SELECT NAME FROM SQLITE_MASTER" in statement
        ]
        writer_reservations = [
            index for index, statement in enumerate(normalized)
            if statement == "BEGIN IMMEDIATE"
        ]
        assert catalog_reads
        assert writer_reservations
        assert writer_reservations[0] < catalog_reads[0]
    finally:
        database.close()


def _cursor_application_id(cursor):
    parts = cursor.split(".", 3)
    assert len(parts) == 4 and parts[0] == "v1"
    return parts[3]


def test_recovery_projection_is_owner_first_read_only_and_validates_private_intent(tmp_path):
    path = tmp_path / "withdrawal-recoveries.sqlite"
    database, operations = _seed_schema(path)
    _seed_application(database, "owned-app", submission_operations=operations)
    _seed_operation(operations, "candidate-1", "owned-app", "reconciliation_required")
    _seed_application(database, "foreign-app", owner="candidate-2")
    foreign_id = candidate_employer_withdrawal_operation_id("candidate-2", "foreign-app")
    _insert_raw_operation(database, foreign_id, "{malformed foreign private payload")
    foreign_submission_id = "foreign-submission:foreign-app"
    database.connection.execute(
        """
        INSERT INTO external_action_operations (
            operation_id, action_type, payload_json, status, result_json,
            error, created_at, updated_at
        ) VALUES (?, 'application.submit', ?, 'succeeded', ?, NULL, ?, ?)
        """,
        (
            foreign_submission_id, "{malformed foreign submission payload",
            "{malformed foreign submission result", _TIMESTAMP, _TIMESTAMP,
        ),
    )
    database.connection.execute(
        "INSERT INTO application_external_actions (application_id, operation_id) VALUES (?, ?)",
        ("foreign-app", foreign_submission_id),
    )
    database.connection.commit()
    database.close()
    baseline = path.read_bytes()

    page = _projection(path).list_page(user_id="candidate-1")
    assert page["schema_version"] == 1
    assert page["next_after"] is None
    assert page["items"] == [{
        "application_id": "owned-app",
        "state_version": 2,
        "application_status": "applied",
        "operation_status": "reconciliation_required",
        "action_kind": "employer_withdrawal",
        "updated_at": page["items"][0]["updated_at"],
    }]
    serialized = json.dumps(page)
    for private in (foreign_id, "provider-submission:owned-app",
                    "provider-submission:foreign-app", "malformed foreign private payload"):
        assert private not in serialized
    assert path.read_bytes() == baseline
    assert not path.with_name(path.name + "-wal").exists()
    assert not path.with_name(path.name + "-shm").exists()


@pytest.mark.parametrize(
    "status",
    ["prepared", "in_progress", "failed", "reconciliation_required", "succeeded"],
)
def test_recovery_projection_surfaces_all_retry_or_reconciliation_states(tmp_path, status):
    path = tmp_path / (status + ".sqlite")
    database, operations = _seed_schema(path)
    _seed_application(database, "application-1", submission_operations=operations)
    _seed_operation(operations, "candidate-1", "application-1", status)
    database.close()

    page = _projection(path).list_page(user_id="candidate-1")
    assert len(page["items"]) == 1
    assert page["items"][0]["operation_status"] == status
    assert page["items"][0]["application_status"] == "applied"


def test_recovery_projection_uses_bounded_owner_status_keyset_and_sparse_cursor(tmp_path):
    path = tmp_path / "sparse-recovery.sqlite"
    database, operations = _seed_schema(path)
    for index in range(SQLiteCandidateWithdrawalRecoveryProjection.SCAN_LIMIT + 1):
        application_id = f"application-{index:03d}"
        _seed_application(
            database, application_id,
            submission_operations=operations if index == SQLiteCandidateWithdrawalRecoveryProjection.SCAN_LIMIT else None,
        )
    _seed_operation(
        operations, "candidate-1",
        f"application-{SQLiteCandidateWithdrawalRecoveryProjection.SCAN_LIMIT:03d}",
        "succeeded",
    )
    database.close()

    first = _projection(path).list_page(user_id="candidate-1", limit=25)
    assert first["items"] == []
    assert _cursor_application_id(first["next_after"]) == (
        f"application-{SQLiteCandidateWithdrawalRecoveryProjection.SCAN_LIMIT - 1:03d}"
    )
    second = _projection(path).list_page(
        user_id="candidate-1", limit=25, after=first["next_after"]
    )
    assert [item["application_id"] for item in second["items"]] == [
        f"application-{SQLiteCandidateWithdrawalRecoveryProjection.SCAN_LIMIT:03d}"
    ]
    assert second["next_after"] is None


def test_recovery_projection_paginates_pending_operations_in_application_order(tmp_path):
    path = tmp_path / "recovery-pages.sqlite"
    database, operations = _seed_schema(path)
    statuses = ["prepared", "in_progress", "failed", "reconciliation_required", "succeeded"]
    for index in range(12):
        application_id = f"application-{index:02d}"
        _seed_application(database, application_id, submission_operations=operations)
        _seed_operation(operations, "candidate-1", application_id, statuses[index % len(statuses)])
    database.close()

    projection = _projection(path)
    first = projection.list_page(user_id="candidate-1", limit=5)
    second = projection.list_page(
        user_id="candidate-1", limit=5, after=first["next_after"]
    )
    third = projection.list_page(
        user_id="candidate-1", limit=5, after=second["next_after"]
    )
    assert [item["application_id"] for item in first["items"]] == [
        f"application-{index:02d}" for index in range(5)
    ]
    assert _cursor_application_id(first["next_after"]) == "application-04"
    assert [item["application_id"] for item in second["items"]] == [
        f"application-{index:02d}" for index in range(5, 10)
    ]
    assert [item["application_id"] for item in third["items"]] == [
        "application-10", "application-11"
    ]
    assert third["next_after"] is None


@pytest.mark.parametrize("limit", [True, 0, -1, 101, 1.0, "2"])
def test_recovery_projection_rejects_invalid_limits(tmp_path, limit):
    path = tmp_path / "invalid-limit.sqlite"
    database, _ = _seed_schema(path)
    database.close()
    with pytest.raises(ValueError, match="limit"):
        _projection(path).list_page(user_id="candidate-1", limit=limit)


@pytest.mark.parametrize(
    "cursor", ["", " padded", "padded ", "\x01", "\ud800", "x" * 201, "application-04"]
)
def test_recovery_projection_rejects_noncanonical_cursors(tmp_path, cursor):
    path = tmp_path / "invalid-cursor.sqlite"
    database, _ = _seed_schema(path)
    database.close()
    with pytest.raises(ValueError):
        _projection(path).list_page(user_id="candidate-1", after=cursor)


def test_recovery_projection_fails_closed_for_malformed_owned_operation(tmp_path):
    path = tmp_path / "malformed-owned.sqlite"
    database, _ = _seed_schema(path)
    _seed_application(database, "owned-app")
    operation_id = candidate_employer_withdrawal_operation_id("candidate-1", "owned-app")
    _insert_raw_operation(database, operation_id, "{malformed owned payload")
    database.close()

    with pytest.raises(ValueError, match="Persisted candidate withdrawal recovery operation"):
        _projection(path).list_page(user_id="candidate-1")


def test_recovery_projection_rejects_mismatched_success_result(tmp_path):
    path = tmp_path / "mismatched-result.sqlite"
    database, operations = _seed_schema(path)
    _seed_application(database, "owned-app", submission_operations=operations)
    _seed_operation(
        operations, "candidate-1", "owned-app", "succeeded",
        result_override={
            "application_id": "other-app",
            "provider_submission_id": "provider-submission:owned-app",
            "provider_withdrawal_id": "sandbox-withdrawal:owned-app",
        },
    )
    database.close()

    with pytest.raises(ValueError, match="Persisted candidate withdrawal recovery operation"):
        _projection(path).list_page(user_id="candidate-1")


def test_recovery_query_uses_global_withdrawable_owner_keyset_index(tmp_path):
    path = tmp_path / "recovery-query-plan.sqlite"
    database, _ = _seed_schema(path)
    try:
        plan = database.connection.execute(
            """
            EXPLAIN QUERY PLAN
            SELECT application_id, status, version, updated_at
            FROM job_applications
            WHERE user_id = ?
              AND status IN ('applied', 'interview', 'offer')
              AND application_id > ?
            ORDER BY application_id LIMIT ?
            """,
            ("candidate-1", "", 251),
        ).fetchall()
        details = [row[3] for row in plan]
        assert any("idx_applications_withdrawable_owner_id" in detail for detail in details)
        assert not any("USE TEMP B-TREE" in detail for detail in details)
    finally:
        database.close()


def test_recovery_projection_uses_one_global_250_row_scan_across_statuses(tmp_path, monkeypatch):
    path = tmp_path / "globally-bounded-recovery-scan.sqlite"
    database, _ = _seed_schema(path)
    statuses = ("applied", "interview", "offer", "withdrawn", "rejected", "saved")
    eligible_ids = []
    rows = []
    for index in range(600):
        application_id = f"application-{index:04d}"
        status = statuses[index % len(statuses)]
        if status in {"applied", "interview", "offer"}:
            eligible_ids.append(application_id)
        rows.append((
            application_id, "candidate-1", "job-" + application_id, "company-1",
            status, _TIMESTAMP, _TIMESTAMP, 2, 1, "Platform Engineer", "[]",
        ))
    database.connection.executemany(
        """
        INSERT INTO job_applications (
            application_id, user_id, job_id, company_id, status, created_at,
            updated_at, version, serialization_version, job_title, job_skills_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    database.connection.commit()
    database.close()

    statements = []
    original_open_read_only = SQLiteDatabase.open_read_only

    def traced_open_read_only(database_path):
        opened = original_open_read_only(database_path)
        opened.connection.set_trace_callback(statements.append)
        return opened

    monkeypatch.setattr(SQLiteDatabase, "open_read_only", traced_open_read_only)
    page = _projection(path).list_page(user_id="candidate-1", limit=25)

    candidate_queries = [
        statement for statement in statements
        if "SELECT application_id, status, version, updated_at" in statement
        and "FROM job_applications" in statement
    ]
    assert len(candidate_queries) == 1
    assert "LIMIT 251" in candidate_queries[0]
    assert page["items"] == []
    assert _cursor_application_id(page["next_after"]) == eligible_ids[
        SQLiteCandidateWithdrawalRecoveryProjection.SCAN_LIMIT - 1
    ]


def test_candidate_withdrawal_recovery_http_is_read_only_authenticated_and_documented(tmp_path):
    path = tmp_path / "recovery-http.sqlite"
    database, operations = _seed_schema(path)
    _seed_application(database, "owned-app", submission_operations=operations)
    _seed_operation(operations, "candidate-1", "owned-app", "succeeded")
    database.close()
    provider_calls = []

    runtime = RuntimeCandidateApp(
        database_path=str(path),
        jobs=(),
        resolve_bearer=lambda token: "candidate-1" if token == "valid" else None,
        withdrawal_outcome_plan=lambda *args: provider_calls.append(args),
    )
    try:
        status, headers, body = _request(runtime)
        assert status == "200 OK"
        assert headers["Cache-Control"] == "no-store"
        assert body["schema_version"] == 1
        assert body["items"][0]["application_id"] == "owned-app"
        assert body["items"][0]["operation_status"] == "succeeded"
        assert set(body["items"][0]) == {
            "application_id", "state_version", "application_status",
            "operation_status", "action_kind", "updated_at",
        }
        assert "provider-submission:owned-app" not in json.dumps(body)
        assert "candidate-application-withdrawal:" not in json.dumps(body)
        assert provider_calls == []

        assert _request(runtime, token=None)[0] == "401 Unauthorized"
        method_status, method_headers, _ = _request(runtime, method="POST")
        assert method_status == "405 Method Not Allowed"
        assert method_headers["Allow"] == "GET"
        for query in ("limit=0", "limit=101", "limit=1&limit=2", "owner=foreign", "after=", "after=application-04"):
            assert _request(runtime, query=query)[0] == "400 Bad Request"

        operation = candidate_approval_openapi_document()["paths"][
            "/v1/candidate/withdrawal-recoveries"
        ]["get"]
        assert operation["security"] == [{"bearerAuth": []}]
        after_schema = next(
            parameter["schema"] for parameter in operation["parameters"]
            if parameter["name"] == "after"
        )
        assert after_schema["maxLength"] == 256
        schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
        assert schema["properties"]["next_after"]["maxLength"] == 256
        assert operation["responses"]["409"]["description"].startswith(
            "The owner-scoped recovery collection changed"
        )
        assert schema["additionalProperties"] is False
        assert set(schema["properties"]["items"]["items"]["required"]) == set(body["items"][0])
    finally:
        runtime.close()



def test_recovery_projection_rejects_withdrawal_rebound_to_another_submission(tmp_path):
    path = tmp_path / "rebound-submission.sqlite"
    database, operations = _seed_schema(path)
    _seed_application(database, "owned-app", submission_operations=operations)
    _seed_operation(
        operations, "candidate-1", "owned-app", "in_progress",
        payload_override={
            "application_id": "owned-app",
            "provider_submission_id": "different-provider-submission",
        },
    )
    database.close()

    with pytest.raises(ValueError, match="Persisted candidate withdrawal submission binding"):
        _projection(path).list_page(user_id="candidate-1")


def _make_withdrawal_intent(database, operations, application_id, owner="candidate-1"):
    submission_id = "submission:" + application_id
    provider_submission_id = "provider-submission:" + application_id
    operations.create(ExternalActionOperation(
        operation_id=submission_id,
        action_type="application.submit",
        payload={"application_id": application_id},
    ))
    operations.transition(
        submission_id, ExternalActionStatus.PREPARED, ExternalActionStatus.IN_PROGRESS
    )
    operations.transition(
        submission_id, ExternalActionStatus.IN_PROGRESS, ExternalActionStatus.SUCCEEDED,
        result={"provider_submission_id": provider_submission_id},
    )
    database.connection.execute(
        "INSERT INTO application_external_actions (application_id, operation_id) VALUES (?, ?)",
        (application_id, submission_id),
    )
    _seed_operation(operations, owner, application_id, "in_progress")


def test_recovery_cursor_fails_closed_when_older_ineligible_application_becomes_visible(tmp_path):
    path = tmp_path / "recovery-cursor-stale-older-row.sqlite"
    database, operations = _seed_schema(path)
    _seed_application(database, "application-00", status="saved")
    for application_id in ("application-01", "application-02"):
        _seed_application(database, application_id, submission_operations=operations)
        _seed_operation(operations, "candidate-1", application_id, "in_progress")
    database.close()

    projection = _projection(path)
    first = projection.list_page(user_id="candidate-1", limit=1)
    assert [item["application_id"] for item in first["items"]] == ["application-01"]
    assert _cursor_application_id(first["next_after"]) == "application-01"

    database, operations = _seed_schema(path)
    try:
        database.connection.execute(
            "UPDATE job_applications SET status = 'applied', version = version + 1, updated_at = ? WHERE application_id = ?",
            (_TIMESTAMP, "application-00"),
        )
        _make_withdrawal_intent(database, operations, "application-00")
        database.connection.commit()
    finally:
        database.close()

    with pytest.raises(CandidateWithdrawalRecoveryCursorStaleError):
        projection.list_page(user_id="candidate-1", limit=1, after=first["next_after"])
    refreshed = projection.list_page(user_id="candidate-1", limit=1)
    assert [item["application_id"] for item in refreshed["items"]] == ["application-00"]


def test_recovery_cursor_is_not_invalidated_by_another_candidate_mutation(tmp_path):
    path = tmp_path / "recovery-cursor-foreign-owner.sqlite"
    database, operations = _seed_schema(path)
    for application_id in ("application-01", "application-02"):
        _seed_application(database, application_id, submission_operations=operations)
        _seed_operation(operations, "candidate-1", application_id, "in_progress")
    _seed_application(database, "foreign-application", owner="candidate-2", status="saved")
    database.close()

    projection = _projection(path)
    first = projection.list_page(user_id="candidate-1", limit=1)
    database = SQLiteDatabase(str(path))
    try:
        database.connection.execute(
            "UPDATE job_applications SET status = 'applied', version = version + 1, updated_at = ? WHERE application_id = ?",
            (_TIMESTAMP, "foreign-application"),
        )
        database.connection.commit()
    finally:
        database.close()
    second = projection.list_page(user_id="candidate-1", limit=1, after=first["next_after"])
    assert [item["application_id"] for item in second["items"]] == ["application-02"]


def test_recovery_cursor_invalidates_when_withdrawal_operation_changes_between_pages(tmp_path):
    path = tmp_path / "recovery-cursor-operation-change.sqlite"
    database, operations = _seed_schema(path)
    operation_ids = []
    for application_id in ("application-01", "application-02"):
        _seed_application(database, application_id, submission_operations=operations)
        operation_ids.append(_seed_operation(operations, "candidate-1", application_id, "in_progress"))
    database.close()

    projection = _projection(path)
    first = projection.list_page(user_id="candidate-1", limit=1)
    database = SQLiteDatabase(str(path))
    try:
        operations = SQLiteExternalActionOperationRepository(database)
        operations.transition(
            operation_ids[1], ExternalActionStatus.IN_PROGRESS,
            ExternalActionStatus.RECONCILIATION_REQUIRED,
            error="synthetic provider outcome became ambiguous",
        )
    finally:
        database.close()
    with pytest.raises(CandidateWithdrawalRecoveryCursorStaleError):
        projection.list_page(user_id="candidate-1", limit=1, after=first["next_after"])


def test_recovery_cursor_stale_http_response_requires_first_page_reload(tmp_path):
    path = tmp_path / "recovery-cursor-stale-http.sqlite"
    database, operations = _seed_schema(path)
    _seed_application(database, "application-00", status="saved")
    for application_id in ("application-01", "application-02"):
        _seed_application(database, application_id, submission_operations=operations)
        _seed_operation(operations, "candidate-1", application_id, "in_progress")
    database.close()

    runtime = RuntimeCandidateApp(
        database_path=str(path), jobs=(),
        resolve_bearer=lambda token: "candidate-1" if token == "valid" else None,
    )
    try:
        status, _, first = _request(runtime, query="limit=1")
        assert status == "200 OK" and first["next_after"] is not None
        database, operations = _seed_schema(path)
        try:
            database.connection.execute(
                "UPDATE job_applications SET status = 'applied', version = version + 1, updated_at = ? WHERE application_id = ?",
                (_TIMESTAMP, "application-00"),
            )
            _make_withdrawal_intent(database, operations, "application-00")
            database.connection.commit()
        finally:
            database.close()
        status, _, body = _request(runtime, query="limit=1&after=" + first["next_after"])
        assert status == "409 Conflict"
        assert body == {"error": "recovery_cursor_stale"}
        refreshed_status, _, refreshed = _request(runtime, query="limit=1")
        assert refreshed_status == "200 OK"
        assert refreshed["items"][0]["application_id"] == "application-00"
    finally:
        runtime.close()



@pytest.mark.parametrize(
    ("mutation", "stale_owners"),
    [
        ("application_owner_transfer", {"candidate-1", "candidate-2"}),
        ("application_delete", {"candidate-1"}),
        ("submission_link_delete", {"candidate-1"}),
        ("submission_link_update", {"candidate-1"}),
        ("submission_operation_update", {"candidate-1"}),
        ("withdrawal_operation_delete", {"candidate-1"}),
        ("unbound_withdrawal_insert", {"candidate-1", "candidate-2"}),
    ],
)
def test_recovery_cursor_revision_tracks_every_source_mutation(
    tmp_path, mutation, stale_owners
):
    path = tmp_path / f"recovery-revision-mutation-{mutation}.sqlite"
    database, operations = _seed_schema(path)
    for owner in ("candidate-1", "candidate-2"):
        for suffix in ("01", "02"):
            application_id = f"{owner}-{suffix}"
            _seed_application(
                database, application_id, owner=owner,
                submission_operations=operations,
            )
            _seed_operation(operations, owner, application_id, "in_progress")
    database.close()

    projection = _projection(path)
    cursors = {}
    for owner in ("candidate-1", "candidate-2"):
        first = projection.list_page(user_id=owner, limit=1)
        assert len(first["items"]) == 1
        assert first["next_after"] is not None
        cursors[owner] = first["next_after"]

    changed_application = "candidate-1-02"
    database = SQLiteDatabase(str(path))
    try:
        if mutation == "application_owner_transfer":
            database.connection.execute(
                "UPDATE job_applications SET user_id = ? WHERE application_id = ?",
                ("candidate-2", changed_application),
            )
        elif mutation == "application_delete":
            database.connection.execute(
                "DELETE FROM job_applications WHERE application_id = ?",
                (changed_application,),
            )
        elif mutation == "submission_link_delete":
            database.connection.execute(
                "DELETE FROM application_external_actions WHERE application_id = ?",
                (changed_application,),
            )
        elif mutation == "submission_link_update":
            database.connection.execute(
                "UPDATE application_external_actions SET operation_id = ? "
                "WHERE application_id = ?",
                ("tampered-submission-link", changed_application),
            )
        elif mutation == "submission_operation_update":
            database.connection.execute(
                "UPDATE external_action_operations SET result_json = ? "
                "WHERE operation_id = ?",
                (
                    json.dumps({"provider_submission_id": "rebound-submission"}),
                    "submission:" + changed_application,
                ),
            )
        elif mutation == "withdrawal_operation_delete":
            operation_id = candidate_employer_withdrawal_operation_id(
                "candidate-1", changed_application
            )
            database.connection.execute(
                "DELETE FROM external_action_operations WHERE operation_id = ?",
                (operation_id,),
            )
        elif mutation == "unbound_withdrawal_insert":
            database.connection.execute(
                """
                INSERT INTO external_action_operations (
                    operation_id, action_type, payload_json, status, result_json,
                    error, created_at, updated_at
                ) VALUES (?, 'application.withdraw', ?, 'in_progress', NULL, NULL, ?, ?)
                """,
                ("unbound-withdrawal", "{malformed payload", _TIMESTAMP, _TIMESTAMP),
            )
        else:
            raise AssertionError(mutation)
        database.connection.commit()
    finally:
        database.close()

    for owner, cursor in cursors.items():
        if owner in stale_owners:
            with pytest.raises(CandidateWithdrawalRecoveryCursorStaleError):
                projection.list_page(user_id=owner, limit=1, after=cursor)
        else:
            second = projection.list_page(user_id=owner, limit=1, after=cursor)
            assert [item["application_id"] for item in second["items"]] == [
                f"{owner}-02"
            ]
