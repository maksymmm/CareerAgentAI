from __future__ import annotations

import sqlite3
from typing import Any, Mapping

import pytest

from career_agent_ai.application.external_actions.external_action_operation import (
    ExternalActionOperation,
    ExternalActionStatus,
)
from career_agent_ai.application.external_actions.external_action_repository import (
    OperationConflictError,
)
from career_agent_ai.application.external_actions.external_action_service import (
    AmbiguousExternalActionError,
    ExternalActionService,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_external_action_repository import (
    SQLiteExternalActionOperationRepository,
)


class RecordingAdapter:
    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[tuple[str, str, Mapping[str, Any]]] = []
        self.error = error

    def execute(
        self,
        operation_id: str,
        action_type: str,
        payload: Mapping[str, Any],
    ) -> Mapping[str, Any]:
        self.calls.append((operation_id, action_type, payload))
        if self.error is not None:
            raise self.error
        return {"provider_reference": "ref-123"}


def make_service(
    database: SQLiteDatabase,
    adapter: RecordingAdapter,
) -> tuple[ExternalActionService, SQLiteExternalActionOperationRepository]:
    repository = SQLiteExternalActionOperationRepository(database)
    return ExternalActionService(repository, adapter), repository


def test_approved_operation_persists_intent_and_success(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "actions.sqlite"))
    adapter = RecordingAdapter()
    service, repository = make_service(database, adapter)

    prepared = service.prepare("apply:job-42:user-7", "job_application", {"job_id": "42"})
    succeeded = service.execute(prepared.operation_id, human_approved=True)

    assert prepared.status == ExternalActionStatus.PREPARED
    assert succeeded.status == ExternalActionStatus.SUCCEEDED
    assert succeeded.result == {"provider_reference": "ref-123"}
    assert repository.get(prepared.operation_id) == succeeded
    assert len(adapter.calls) == 1


def test_duplicate_invocation_returns_terminal_result_without_second_call():
    database = SQLiteDatabase()
    adapter = RecordingAdapter()
    service, _ = make_service(database, adapter)
    service.prepare("message:1", "recruiter_message", {"body": "Hello"})

    first = service.execute("message:1", human_approved=True)
    duplicate = service.execute("message:1", human_approved=True)

    assert duplicate == first
    assert len(adapter.calls) == 1


def test_prepare_is_idempotent_but_rejects_identifier_reuse():
    service, _ = make_service(SQLiteDatabase(), RecordingAdapter())

    first = service.prepare("operation-1", "application", {"job": "1"})
    duplicate = service.prepare("operation-1", "application", {"job": "1"})

    assert duplicate == first
    with pytest.raises(OperationConflictError):
        service.prepare("operation-1", "application", {"job": "2"})


def test_execution_requires_explicit_human_approval():
    adapter = RecordingAdapter()
    service, repository = make_service(SQLiteDatabase(), adapter)
    service.prepare("operation-1", "application", {})

    with pytest.raises(PermissionError, match="human approval"):
        service.execute("operation-1", human_approved=False)

    assert repository.get("operation-1").status == ExternalActionStatus.PREPARED
    assert adapter.calls == []


@pytest.mark.parametrize("approval", ["false", "true", 1, None, object()])
def test_execution_rejects_non_boolean_human_approval(approval):
    adapter = RecordingAdapter()
    service, repository = make_service(SQLiteDatabase(), adapter)
    service.prepare("operation-strict-approval", "application", {})

    with pytest.raises(TypeError, match="boolean"):
        service.execute(
            "operation-strict-approval",
            human_approved=approval,
        )

    assert (
        repository.get("operation-strict-approval").status
        == ExternalActionStatus.PREPARED
    )
    assert adapter.calls == []


def test_execution_policy_requires_literal_boolean():
    database = SQLiteDatabase()
    repository = SQLiteExternalActionOperationRepository(database)
    adapter = RecordingAdapter()
    service = ExternalActionService(
        repository,
        adapter,
        execution_allowed=lambda: "false",
    )
    service.prepare("operation-policy-bool", "application", {})

    with pytest.raises(TypeError, match="execution_allowed"):
        service.execute("operation-policy-bool", human_approved=True)

    assert repository.get("operation-policy-bool").status == ExternalActionStatus.PREPARED
    assert adapter.calls == []


def test_reconciliation_resolution_requires_literal_boolean():
    database = SQLiteDatabase()
    adapter = RecordingAdapter()
    service, repository = make_service(database, adapter)
    repository.create(
        ExternalActionOperation("operation-reconcile-bool", "application", {})
    )
    repository.transition(
        "operation-reconcile-bool",
        ExternalActionStatus.PREPARED,
        ExternalActionStatus.IN_PROGRESS,
    )
    repository.transition(
        "operation-reconcile-bool",
        ExternalActionStatus.IN_PROGRESS,
        ExternalActionStatus.RECONCILIATION_REQUIRED,
        error="ambiguous",
    )

    with pytest.raises(TypeError, match="confirmed_succeeded"):
        service.resolve_reconciliation(
            "operation-reconcile-bool",
            confirmed_succeeded="false",
        )

    assert (
        repository.get("operation-reconcile-bool").status
        == ExternalActionStatus.RECONCILIATION_REQUIRED
    )


def test_prepare_rejects_non_finite_json_before_persisting_intent():
    adapter = RecordingAdapter()
    service, repository = make_service(SQLiteDatabase(), adapter)

    with pytest.raises(ValueError, match="JSON-serializable"):
        service.prepare(
            "operation-non-finite-payload",
            "application",
            {"score": float("nan")},
        )

    assert repository.get("operation-non-finite-payload") is None
    assert adapter.calls == []


def test_provider_failure_errors_are_redacted_before_persistence():
    adapter = RecordingAdapter(
        RuntimeError(
            "Authorization: Bearer super-secret-token api_key=very-secret-value"
        )
    )
    service, repository = make_service(SQLiteDatabase(), adapter)
    service.prepare("operation-secret-error", "application", {})

    failed = service.execute("operation-secret-error", human_approved=True)

    assert failed.status == ExternalActionStatus.FAILED
    assert "super-secret-token" not in failed.error
    assert "very-secret-value" not in failed.error
    assert failed.error.count("[REDACTED]") >= 2
    assert repository.get("operation-secret-error").error == failed.error


def test_adapter_failure_is_persisted_and_not_retried():
    adapter = RecordingAdapter(RuntimeError("provider unavailable"))
    service, _ = make_service(SQLiteDatabase(), adapter)
    service.prepare("operation-1", "application", {})

    failed = service.execute("operation-1", human_approved=True)
    duplicate = service.execute("operation-1", human_approved=True)

    assert failed.status == ExternalActionStatus.FAILED
    assert failed.error == "provider unavailable"
    assert duplicate == failed
    assert len(adapter.calls) == 1


def test_restart_marks_in_progress_operation_for_reconciliation(tmp_path):
    path = str(tmp_path / "actions.sqlite")
    first_database = SQLiteDatabase(path)
    _, first_repository = make_service(first_database, RecordingAdapter())
    first_repository.create(ExternalActionOperation("operation-1", "application", {}))
    first_repository.transition(
        "operation-1",
        ExternalActionStatus.PREPARED,
        ExternalActionStatus.IN_PROGRESS,
    )
    first_database.close()

    adapter = RecordingAdapter()
    second_database = SQLiteDatabase(path)
    restarted_service, _ = make_service(second_database, adapter)
    recovered = restarted_service.execute("operation-1", human_approved=True)

    assert recovered.status == ExternalActionStatus.RECONCILIATION_REQUIRED
    assert "ambiguous outcome" in recovered.error
    assert adapter.calls == []


@pytest.mark.parametrize(
    "column,value",
    [
        ("payload_json", "not-json"),
        ("payload_json", "[]"),
        ("status", "failed"),
        ("created_at", "not-a-date"),
    ],
)
def test_malformed_persisted_state_is_rejected(column, value):
    database = SQLiteDatabase()
    _, repository = make_service(database, RecordingAdapter())
    repository.create(ExternalActionOperation("operation-1", "application", {}))
    database.connection.execute(
        f"UPDATE external_action_operations SET {column} = ? WHERE operation_id = ?",
        (value, "operation-1"),
    )
    database.connection.commit()

    with pytest.raises(ValueError, match="malformed"):
        repository.get("operation-1")


def test_repository_validates_json_and_transitions():
    _, repository = make_service(SQLiteDatabase(), RecordingAdapter())

    with pytest.raises(ValueError, match="JSON-serializable"):
        repository.create(ExternalActionOperation("bad-json", "application", {"bad": object()}))
    with pytest.raises(ValueError, match="must be prepared"):
        repository.create(
            ExternalActionOperation(
                "already-running",
                "application",
                {},
                status=ExternalActionStatus.IN_PROGRESS,
            )
        )
    with pytest.raises(ValueError, match="Invalid external-action transition"):
        repository.transition(
            "missing",
            ExternalActionStatus.PREPARED,
            ExternalActionStatus.SUCCEEDED,
            result={},
        )
    with pytest.raises(OperationConflictError):
        repository.transition(
            "missing",
            ExternalActionStatus.PREPARED,
            ExternalActionStatus.IN_PROGRESS,
        )


def test_unknown_operation_and_invalid_identifiers_are_rejected():
    service, repository = make_service(SQLiteDatabase(), RecordingAdapter())

    with pytest.raises(KeyError, match="Unknown"):
        service.execute("missing", human_approved=True)
    with pytest.raises(ValueError):
        repository.get("  ")
    with pytest.raises(ValueError):
        service.prepare("", "application", {})
    with pytest.raises(ValueError):
        service.prepare("operation-1", "", {})


def test_provider_success_write_failure_moves_operation_to_reconciliation():
    class FailingSuccessRepository(SQLiteExternalActionOperationRepository):
        def __init__(self, database):
            super().__init__(database)
            self.failed_once = False

        def transition(
            self,
            operation_id,
            expected_status,
            status,
            *,
            result=None,
            error=None,
        ):
            if status == ExternalActionStatus.SUCCEEDED and not self.failed_once:
                self.failed_once = True
                raise sqlite3.OperationalError("terminal success write unavailable")
            return super().transition(
                operation_id,
                expected_status,
                status,
                result=result,
                error=error,
            )

    database = SQLiteDatabase()
    repository = FailingSuccessRepository(database)
    adapter = RecordingAdapter()
    service = ExternalActionService(repository, adapter)
    service.prepare("operation-success-write", "application", {"job": "1"})

    result = service.execute("operation-success-write", human_approved=True)

    assert result.status == ExternalActionStatus.RECONCILIATION_REQUIRED
    assert "Provider returned success" in result.error
    assert len(adapter.calls) == 1


def test_failed_operation_can_be_explicitly_reopened_for_safe_retry():
    adapter = RecordingAdapter(RuntimeError("definite pre-provider failure"))
    service, repository = make_service(SQLiteDatabase(), adapter)
    service.prepare("operation-retry", "application", {"job": "1"})
    failed = service.execute("operation-retry", human_approved=True)
    assert failed.status == ExternalActionStatus.FAILED

    reopened = service.reopen_failed("operation-retry")
    assert reopened.status == ExternalActionStatus.PREPARED
    assert reopened.error is None

    adapter.error = None
    succeeded = service.execute("operation-retry", human_approved=True)
    assert succeeded.status == ExternalActionStatus.SUCCEEDED
    assert repository.get("operation-retry") == succeeded
    assert len(adapter.calls) == 2


@pytest.mark.parametrize(
    "adapter_error,failed_target",
    [
        (RuntimeError("definite provider failure"), ExternalActionStatus.FAILED),
        (
            AmbiguousExternalActionError("ambiguous provider outcome"),
            ExternalActionStatus.RECONCILIATION_REQUIRED,
        ),
    ],
)
def test_provider_failure_write_failure_falls_back_to_reconciliation(
    adapter_error, failed_target
):
    class FailingOutcomeRepository(SQLiteExternalActionOperationRepository):
        def __init__(self, database):
            super().__init__(database)
            self.failed_once = False

        def transition(
            self,
            operation_id,
            expected_status,
            status,
            *,
            result=None,
            error=None,
        ):
            if status == failed_target and not self.failed_once:
                self.failed_once = True
                raise sqlite3.OperationalError("terminal failure write unavailable")
            return super().transition(
                operation_id,
                expected_status,
                status,
                result=result,
                error=error,
            )

    database = SQLiteDatabase()
    repository = FailingOutcomeRepository(database)
    adapter = RecordingAdapter(adapter_error)
    service = ExternalActionService(repository, adapter)
    service.prepare("operation-failure-write", "application", {"job": "1"})

    result = service.execute("operation-failure-write", human_approved=True)

    assert result.status == ExternalActionStatus.RECONCILIATION_REQUIRED
    assert repository.get("operation-failure-write") == result
    assert len(adapter.calls) == 1


def test_failed_terminal_commit_rolls_back_before_reconciliation(tmp_path):
    class FailSecondCommitConnection:
        def __init__(self, inner):
            self._inner = inner
            self._commits = 0
            self.rollback_calls = 0

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def commit(self):
            self._commits += 1
            if self._commits == 2:
                raise sqlite3.OperationalError("simulated terminal commit failure")
            return self._inner.commit()

        def rollback(self):
            self.rollback_calls += 1
            return self._inner.rollback()

    path = str(tmp_path / "terminal-commit.sqlite")
    database = SQLiteDatabase(path)
    adapter = RecordingAdapter()
    service, repository = make_service(database, adapter)
    service.prepare("operation-commit-failure", "application", {"job": "1"})

    wrapped = FailSecondCommitConnection(database.connection)
    database._connection = wrapped
    result = service.execute("operation-commit-failure", human_approved=True)

    assert result.status == ExternalActionStatus.RECONCILIATION_REQUIRED
    assert wrapped.rollback_calls >= 1
    assert len(adapter.calls) == 1
    database.close()

    restarted = SQLiteDatabase(path)
    restarted_repository = SQLiteExternalActionOperationRepository(restarted)
    durable = restarted_repository.get("operation-commit-failure")
    assert durable is not None
    assert durable.status == ExternalActionStatus.RECONCILIATION_REQUIRED
    restarted.close()



def test_repository_read_is_allowed_inside_caller_transaction_without_committing(tmp_path):
    path = str(tmp_path / "caller-read.sqlite")
    database = SQLiteDatabase(path)
    _, repository = make_service(database, RecordingAdapter())
    expected = repository.create(ExternalActionOperation("readable", "application", {"job": "42"}))
    database.connection.execute("CREATE TABLE caller_sentinel (value TEXT)")
    database.connection.commit()
    database.connection.execute("BEGIN")
    database.connection.execute("INSERT INTO caller_sentinel VALUES ('uncommitted')")
    observer = sqlite3.connect(path)
    try:
        assert repository.get("readable") == expected
        assert database.connection.in_transaction
        assert observer.execute("SELECT COUNT(*) FROM caller_sentinel").fetchone()[0] == 0
        database.connection.rollback()
        assert observer.execute("SELECT COUNT(*) FROM caller_sentinel").fetchone()[0] == 0
    finally:
        observer.close()
        database.close()


@pytest.mark.parametrize(
    "repository_method",
    ["create", "transition", "replace_prepared_payload", "replace_succeeded_result"],
)
def test_repository_rejects_caller_owned_transaction_without_committing(
    tmp_path, repository_method
):
    path = str(tmp_path / f"caller-owned-{repository_method}.sqlite")
    database = SQLiteDatabase(path)
    adapter = RecordingAdapter()
    service, repository = make_service(database, adapter)
    repository.create(ExternalActionOperation("owned", "application", {"job": "1"}))
    if repository_method == "replace_succeeded_result":
        repository.transition(
            "owned",
            ExternalActionStatus.PREPARED,
            ExternalActionStatus.IN_PROGRESS,
        )
        repository.transition(
            "owned",
            ExternalActionStatus.IN_PROGRESS,
            ExternalActionStatus.SUCCEEDED,
            result={"provider_reference": "ref-123"},
        )

    database.connection.execute("CREATE TABLE caller_sentinel (value TEXT)")
    database.connection.commit()
    database.connection.execute("BEGIN")
    database.connection.execute("INSERT INTO caller_sentinel VALUES ('uncommitted')")

    observer = sqlite3.connect(path)
    try:
        assert observer.execute("SELECT COUNT(*) FROM caller_sentinel").fetchone()[0] == 0
        with pytest.raises(RuntimeError, match="caller-owned transaction"):
            if repository_method == "create":
                repository.create(ExternalActionOperation("new", "application", {}))
            elif repository_method == "get":
                repository.get("owned")
            elif repository_method == "transition":
                repository.transition(
                    "owned",
                    ExternalActionStatus.PREPARED,
                    ExternalActionStatus.IN_PROGRESS,
                )
            elif repository_method == "replace_prepared_payload":
                repository.replace_prepared_payload("owned", {"job": "1"}, {"job": "2"})
            else:
                repository.replace_succeeded_result("owned", {"provider_reference": "changed"})

        assert database.connection.in_transaction
        assert observer.execute("SELECT COUNT(*) FROM caller_sentinel").fetchone()[0] == 0
        database.connection.rollback()
        assert observer.execute("SELECT COUNT(*) FROM caller_sentinel").fetchone()[0] == 0
    finally:
        observer.close()
        database.close()


def test_repository_initialization_rejects_caller_transaction_before_schema_commit(tmp_path):
    path = str(tmp_path / "schema-caller-owned.sqlite")
    database = SQLiteDatabase(path)
    database.connection.execute("CREATE TABLE caller_sentinel (value TEXT)")
    database.connection.commit()
    database.connection.execute("BEGIN")
    database.connection.execute("INSERT INTO caller_sentinel VALUES ('uncommitted')")
    observer = sqlite3.connect(path)

    try:
        with pytest.raises(RuntimeError, match="caller-owned transaction"):
            SQLiteExternalActionOperationRepository(database)

        assert database.connection.in_transaction
        assert observer.execute("SELECT COUNT(*) FROM caller_sentinel").fetchone()[0] == 0
        assert observer.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' "
            "AND name='external_action_operations'"
        ).fetchone()[0] == 0
        database.connection.rollback()
    finally:
        observer.close()
        database.close()



def test_repository_read_failure_does_not_rollback_caller_transaction(tmp_path):
    path = str(tmp_path / "caller-read-failure.sqlite")
    database = SQLiteDatabase(path)
    _, repository = make_service(database, RecordingAdapter())
    repository.create(ExternalActionOperation("read-failure", "application", {"job": "42"}))
    observer = sqlite3.connect(path)
    try:
        database.connection.execute("BEGIN")
        database.connection.execute(
            "UPDATE external_action_operations SET payload_json = ? WHERE operation_id = ?",
            ("not-json", "read-failure"),
        )

        with pytest.raises(ValueError, match="Persisted external-action operation is malformed"):
            repository.get("read-failure")

        assert database.connection.in_transaction
        assert observer.execute(
            "SELECT payload_json FROM external_action_operations WHERE operation_id = ?",
            ("read-failure",),
        ).fetchone()[0] == '{"job":"42"}'

        database.connection.rollback()
        assert observer.execute(
            "SELECT payload_json FROM external_action_operations WHERE operation_id = ?",
            ("read-failure",),
        ).fetchone()[0] == '{"job":"42"}'
    finally:
        observer.close()
        database.close()
