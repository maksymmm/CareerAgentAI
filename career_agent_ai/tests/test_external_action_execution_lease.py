from __future__ import annotations

import multiprocessing as mp
import threading
import time
from datetime import datetime, timedelta, timezone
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
    ExternalActionService,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_external_action_repository import (
    SQLiteExternalActionOperationRepository,
)


class BlockingAdapter:
    def __init__(self) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()
        self.calls: list[str] = []

    def execute(
        self,
        operation_id: str,
        action_type: str,
        payload: Mapping[str, Any],
    ) -> Mapping[str, Any]:
        self.calls.append(operation_id)
        self.entered.set()
        if not self.release.wait(timeout=10):
            raise TimeoutError("test adapter was not released")
        return {"provider_reference": "sandbox-effect-1"}


class ProcessBlockingAdapter:
    def __init__(self, entered, release) -> None:
        self.entered = entered
        self.release = release

    def execute(
        self,
        operation_id: str,
        action_type: str,
        payload: Mapping[str, Any],
    ) -> Mapping[str, Any]:
        self.entered.set()
        if not self.release.wait(timeout=10):
            raise TimeoutError("spawned provider adapter was not released")
        return {"provider_reference": "spawned-sandbox-effect"}


def _spawn_execute_under_lease(path: str, entered, release, results) -> None:
    database = SQLiteDatabase(path)
    try:
        repository = SQLiteExternalActionOperationRepository(database)
        service = ExternalActionService(
            repository,
            ProcessBlockingAdapter(entered, release),
            execution_lease_seconds=1.5,
        )
        service.prepare("calendar:spawned:1", "calendar_accept", {"event": "spawned"})
        result = service.execute("calendar:spawned:1", human_approved=True)
        results.put(("ok", result.status.value))
    except BaseException as exc:
        results.put(("error", repr(exc)))
    finally:
        database.close()


class CountingAdapter:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def execute(
        self,
        operation_id: str,
        action_type: str,
        payload: Mapping[str, Any],
    ) -> Mapping[str, Any]:
        self.calls.append(operation_id)
        return {"provider_reference": "sandbox-effect-1"}


class ForbiddenAdapter:
    def execute(
        self,
        operation_id: str,
        action_type: str,
        payload: Mapping[str, Any],
    ) -> Mapping[str, Any]:
        raise AssertionError("a duplicate or stale owner must not call the provider")


def test_live_execution_lease_is_renewed_and_duplicate_cannot_steal_it(tmp_path):
    path = str(tmp_path / "live-lease.sqlite")
    adapter = BlockingAdapter()
    first_result: list[ExternalActionOperation] = []
    first_errors: list[BaseException] = []

    def first_worker() -> None:
        database = SQLiteDatabase(path)
        try:
            repository = SQLiteExternalActionOperationRepository(database)
            service = ExternalActionService(
                repository,
                adapter,
                execution_lease_seconds=1.5,
            )
            service.prepare("calendar:interview:1", "calendar_accept", {"event": "1"})
            first_result.append(
                service.execute("calendar:interview:1", human_approved=True)
            )
        except BaseException as exc:
            first_errors.append(exc)
        finally:
            database.close()

    first_thread = threading.Thread(target=first_worker)
    first_thread.start()
    assert adapter.entered.wait(timeout=5)

    probe_database = SQLiteDatabase(path)
    probe_repository = SQLiteExternalActionOperationRepository(probe_database)
    initial = probe_repository.get("calendar:interview:1")
    assert initial is not None
    assert initial.status == ExternalActionStatus.IN_PROGRESS
    assert initial.execution_owner
    assert initial.execution_lease_expires_at is not None
    initial_expiry = initial.execution_lease_expires_at

    deadline = time.monotonic() + 3
    renewed = initial
    while time.monotonic() < deadline:
        renewed = probe_repository.get("calendar:interview:1")
        assert renewed is not None
        if renewed.execution_lease_expires_at > initial_expiry:
            break
        time.sleep(0.03)
    assert renewed.execution_lease_expires_at > initial_expiry

    duplicate_result: list[ExternalActionOperation] = []
    duplicate_errors: list[BaseException] = []

    def duplicate_worker() -> None:
        database = SQLiteDatabase(path)
        try:
            repository = SQLiteExternalActionOperationRepository(database)
            service = ExternalActionService(repository, ForbiddenAdapter())
            duplicate_result.append(
                service.execute("calendar:interview:1", human_approved=True)
            )
        except BaseException as exc:
            duplicate_errors.append(exc)
        finally:
            database.close()

    duplicate_thread = threading.Thread(target=duplicate_worker)
    duplicate_thread.start()
    duplicate_thread.join(timeout=5)
    assert not duplicate_thread.is_alive()
    assert duplicate_errors == []
    assert len(duplicate_result) == 1
    assert duplicate_result[0].status == ExternalActionStatus.IN_PROGRESS
    assert duplicate_result[0].execution_owner == initial.execution_owner

    adapter.release.set()
    first_thread.join(timeout=5)
    assert not first_thread.is_alive()
    assert first_errors == []
    assert len(first_result) == 1
    assert first_result[0].status == ExternalActionStatus.SUCCEEDED
    assert first_result[0].execution_owner is None
    assert first_result[0].execution_lease_expires_at is None
    assert first_result[0].execution_fence == 1
    assert adapter.calls == ["calendar:interview:1"]
    probe_database.close()


def test_spawned_process_duplicate_observes_live_lease_without_second_effect(tmp_path):
    path = str(tmp_path / "spawned-live-lease.sqlite")
    context = mp.get_context("spawn")
    entered = context.Event()
    release = context.Event()
    results = context.Queue()
    process = context.Process(
        target=_spawn_execute_under_lease,
        args=(path, entered, release, results),
    )
    process.start()
    assert entered.wait(timeout=10)

    database = SQLiteDatabase(path)
    repository = SQLiteExternalActionOperationRepository(database)
    duplicate = ExternalActionService(repository, ForbiddenAdapter()).execute(
        "calendar:spawned:1",
        human_approved=True,
    )
    assert duplicate.status == ExternalActionStatus.IN_PROGRESS
    assert duplicate.execution_owner

    release.set()
    process.join(timeout=10)
    assert not process.is_alive()
    assert process.exitcode == 0
    assert results.get(timeout=2) == ("ok", ExternalActionStatus.SUCCEEDED.value)

    completed = repository.get("calendar:spawned:1")
    assert completed is not None
    assert completed.status == ExternalActionStatus.SUCCEEDED
    assert completed.execution_fence == 1
    database.close()


def test_expired_execution_is_reconciled_without_provider_replay(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "expired-lease.sqlite"))
    repository = SQLiteExternalActionOperationRepository(database)
    repository.create(ExternalActionOperation("operation-expired", "application", {}))
    old = repository.claim_execution(
        "operation-expired",
        "worker-old",
        datetime.now(timezone.utc) + timedelta(minutes=1),
    )
    database.connection.execute(
        "UPDATE external_action_operations SET execution_lease_expires_at = ? "
        "WHERE operation_id = ?",
        ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(), "operation-expired"),
    )
    database.connection.commit()

    with pytest.raises(OperationConflictError, match="lease expired"):
        repository.finish_execution(
            "operation-expired",
            "worker-old",
            old.execution_fence,
            ExternalActionStatus.SUCCEEDED,
            result={"provider_reference": "late-effect"},
        )

    adapter = CountingAdapter()
    service = ExternalActionService(repository, adapter)
    recovered = service.execute("operation-expired", human_approved=True)

    assert old.execution_fence == 1
    assert recovered.status == ExternalActionStatus.RECONCILIATION_REQUIRED
    assert recovered.execution_owner is None
    assert recovered.execution_lease_expires_at is None
    assert adapter.calls == []
    database.close()


def test_stale_owner_cannot_finish_after_reconciliation_and_new_fence(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "fencing.sqlite"))
    repository = SQLiteExternalActionOperationRepository(database)
    repository.create(ExternalActionOperation("operation-fenced", "application", {}))
    old = repository.claim_execution(
        "operation-fenced",
        "worker-old",
        datetime.now(timezone.utc) + timedelta(minutes=1),
    )
    database.connection.execute(
        "UPDATE external_action_operations SET execution_lease_expires_at = ? "
        "WHERE operation_id = ?",
        ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(), "operation-fenced"),
    )
    database.connection.commit()

    service = ExternalActionService(repository, ForbiddenAdapter())
    reconciled = service.execute("operation-fenced", human_approved=True)
    assert reconciled.status == ExternalActionStatus.RECONCILIATION_REQUIRED
    prepared = service.resolve_reconciliation(
        "operation-fenced",
        confirmed_succeeded=False,
    )
    assert prepared.status == ExternalActionStatus.PREPARED

    new = repository.claim_execution(
        "operation-fenced",
        "worker-new",
        datetime.now(timezone.utc) + timedelta(minutes=1),
    )
    assert new.execution_fence == old.execution_fence + 1
    with pytest.raises(OperationConflictError, match="fencing token"):
        repository.finish_execution(
            "operation-fenced",
            "worker-old",
            old.execution_fence,
            ExternalActionStatus.SUCCEEDED,
            result={"provider_reference": "stale-effect"},
        )

    completed = repository.finish_execution(
        "operation-fenced",
        "worker-new",
        new.execution_fence,
        ExternalActionStatus.SUCCEEDED,
        result={"provider_reference": "current-effect"},
    )
    assert completed.status == ExternalActionStatus.SUCCEEDED
    assert completed.result == {"provider_reference": "current-effect"}
    assert completed.execution_fence == 2
    database.close()


def test_legacy_in_progress_without_lease_fails_closed():
    database = SQLiteDatabase()
    repository = SQLiteExternalActionOperationRepository(database)
    repository.create(ExternalActionOperation("legacy-operation", "application", {}))
    repository.transition(
        "legacy-operation",
        ExternalActionStatus.PREPARED,
        ExternalActionStatus.IN_PROGRESS,
    )

    adapter = CountingAdapter()
    service = ExternalActionService(repository, adapter)
    recovered = service.execute("legacy-operation", human_approved=True)

    assert recovered.status == ExternalActionStatus.RECONCILIATION_REQUIRED
    assert adapter.calls == []
    database.close()


def test_sqlite_repository_adds_lease_columns_to_existing_schema():
    database = SQLiteDatabase()
    database.connection.execute(
        """
        CREATE TABLE external_action_operations (
            operation_id TEXT PRIMARY KEY,
            action_type TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            status TEXT NOT NULL,
            result_json TEXT,
            error TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    database.connection.commit()

    repository = SQLiteExternalActionOperationRepository(database)
    columns = {
        row[1]
        for row in database.connection.execute(
            "PRAGMA table_info(external_action_operations)"
        ).fetchall()
    }

    assert {
        "execution_owner",
        "execution_lease_expires_at",
        "execution_fence",
    }.issubset(columns)
    assert repository.get("missing") is None
    database.close()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"execution_owner": "worker", "execution_lease_expires_at": None},
        {
            "execution_owner": "worker",
            "execution_lease_expires_at": datetime.now(),
        },
        {
            "execution_owner": "worker",
            "execution_lease_expires_at": datetime.now(timezone.utc),
            "execution_fence": 0,
            "status": ExternalActionStatus.PREPARED,
        },
        {
            "execution_owner": "worker",
            "execution_lease_expires_at": "2026-12-02T00:00:00+00:00",
            "execution_fence": 1,
            "status": ExternalActionStatus.IN_PROGRESS,
        },
        {"execution_fence": -1},
        {"execution_fence": True},
    ],
)
def test_operation_rejects_malformed_execution_lease(kwargs):
    with pytest.raises(ValueError):
        ExternalActionOperation(
            "operation-invalid-lease",
            "application",
            {},
            **kwargs,
        )


def test_execution_lease_configuration_rejects_unbounded_values():
    repository = SQLiteExternalActionOperationRepository(SQLiteDatabase())
    for invalid in (True, 0, -1, float("inf"), float("nan"), "60", 10**1000):
        with pytest.raises(ValueError, match="execution_lease_seconds"):
            ExternalActionService(
                repository,
                CountingAdapter(),
                execution_lease_seconds=invalid,
            )
    with pytest.raises(ValueError, match="execution_max_duration_seconds"):
        ExternalActionService(
            repository,
            CountingAdapter(),
            execution_lease_seconds=5,
            execution_max_duration_seconds=4,
        )


def test_stuck_provider_lease_stops_renewing_at_maximum_execution_duration(tmp_path):
    path = str(tmp_path / "max-duration.sqlite")
    adapter = BlockingAdapter()
    first_result: list[ExternalActionOperation] = []
    first_errors: list[BaseException] = []

    def first_worker() -> None:
        database = SQLiteDatabase(path)
        try:
            repository = SQLiteExternalActionOperationRepository(database)
            service = ExternalActionService(
                repository,
                adapter,
                execution_lease_seconds=1.0,
                execution_max_duration_seconds=1.0,
            )
            service.prepare("calendar:stuck:1", "calendar_accept", {"event": "stuck"})
            first_result.append(
                service.execute("calendar:stuck:1", human_approved=True)
            )
        except BaseException as exc:
            first_errors.append(exc)
        finally:
            database.close()

    first_thread = threading.Thread(target=first_worker)
    first_thread.start()
    assert adapter.entered.wait(timeout=5)

    probe_database = SQLiteDatabase(path)
    probe_repository = SQLiteExternalActionOperationRepository(probe_database)
    initial = probe_repository.get("calendar:stuck:1")
    assert initial is not None
    assert initial.execution_lease_expires_at is not None
    deadline = time.monotonic() + 2.5
    current = initial
    while time.monotonic() < deadline:
        current = probe_repository.get("calendar:stuck:1")
        assert current is not None
        if current.execution_lease_expires_at > initial.execution_lease_expires_at:
            break
        time.sleep(0.03)
    assert current.execution_lease_expires_at > initial.execution_lease_expires_at

    # The worker is still blocked in the adapter, but its bounded heartbeat has
    # stopped and the last durable lease has expired.
    time.sleep(2.1)
    recovery_database = SQLiteDatabase(path)
    recovery_repository = SQLiteExternalActionOperationRepository(recovery_database)
    recovery = ExternalActionService(recovery_repository, ForbiddenAdapter())
    recovered = recovery.execute("calendar:stuck:1", human_approved=True)
    assert recovered.status == ExternalActionStatus.RECONCILIATION_REQUIRED

    adapter.release.set()
    first_thread.join(timeout=5)
    assert not first_thread.is_alive()
    assert first_errors == []
    assert len(first_result) == 1
    assert first_result[0].status == ExternalActionStatus.RECONCILIATION_REQUIRED
    assert adapter.calls == ["calendar:stuck:1"]
    recovery_database.close()
    probe_database.close()


def test_repository_rejects_expired_claim_and_invalid_lease_owner():
    database = SQLiteDatabase()
    repository = SQLiteExternalActionOperationRepository(database)
    repository.create(ExternalActionOperation("invalid-claim", "application", {}))

    with pytest.raises(ValueError, match="owner"):
        repository.claim_execution(
            "invalid-claim",
            " ",
            datetime.now(timezone.utc) + timedelta(minutes=1),
        )
    with pytest.raises(ValueError, match="future"):
        repository.claim_execution(
            "invalid-claim",
            "worker",
            datetime.now(timezone.utc) - timedelta(seconds=1),
        )
    database.close()


def test_file_backed_lease_renewal_rejects_wrong_owner_and_stale_fence(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "lease-owner.sqlite"))
    repository = SQLiteExternalActionOperationRepository(database)
    repository.create(ExternalActionOperation("operation-owner", "application", {}))
    claimed = repository.claim_execution(
        "operation-owner",
        "worker-current",
        datetime.now(timezone.utc) + timedelta(minutes=1),
    )
    expiry = datetime.now(timezone.utc) + timedelta(minutes=2)

    assert repository.renew_execution_lease(
        "operation-owner",
        "worker-other",
        claimed.execution_fence,
        expiry,
    ) is False
    assert repository.renew_execution_lease(
        "operation-owner",
        "worker-current",
        claimed.execution_fence + 1,
        expiry,
    ) is False
    database.close()


def test_malformed_lease_expiry_is_reconciled_fail_closed(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "malformed-lease.sqlite"))
    repository = SQLiteExternalActionOperationRepository(database)
    repository.create(ExternalActionOperation("operation-malformed", "application", {}))
    repository.claim_execution(
        "operation-malformed",
        "worker-malformed",
        datetime.now(timezone.utc) + timedelta(minutes=1),
    )
    database.connection.execute(
        "UPDATE external_action_operations SET execution_lease_expires_at = ? "
        "WHERE operation_id = ?",
        ("not-a-timestamp", "operation-malformed"),
    )
    database.connection.commit()

    recovered = repository.reconcile_expired_execution(
        "operation-malformed",
        datetime.now(timezone.utc),
        error="Malformed lease expiry requires provider reconciliation.",
    )
    assert recovered.status == ExternalActionStatus.RECONCILIATION_REQUIRED
    assert recovered.execution_owner is None
    assert recovered.execution_lease_expires_at is None
    database.close()


def test_in_memory_repository_does_not_claim_cross_thread_heartbeat_support():
    database = SQLiteDatabase()
    repository = SQLiteExternalActionOperationRepository(database)
    repository.create(ExternalActionOperation("memory-lease", "application", {}))
    claimed = repository.claim_execution(
        "memory-lease",
        "worker-memory",
        datetime.now(timezone.utc) + timedelta(minutes=1),
    )

    renewed = repository.renew_execution_lease(
        "memory-lease",
        "worker-memory",
        claimed.execution_fence,
        datetime.now(timezone.utc) + timedelta(minutes=2),
    )
    assert renewed is False
    database.close()


def test_generic_transition_cannot_bypass_a_persisted_execution_lease(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "generic-transition-lease.sqlite"))
    repository = SQLiteExternalActionOperationRepository(database)
    repository.create(ExternalActionOperation("operation-transition-lease", "application", {}))
    claimed = repository.claim_execution(
        "operation-transition-lease",
        "worker-current",
        datetime.now(timezone.utc) + timedelta(minutes=1),
    )

    with pytest.raises(OperationConflictError):
        repository.transition(
            "operation-transition-lease",
            ExternalActionStatus.IN_PROGRESS,
            ExternalActionStatus.RECONCILIATION_REQUIRED,
            error="must use the lease-aware reconciliation path",
        )

    current = repository.get("operation-transition-lease")
    assert current is not None
    assert current.status == ExternalActionStatus.IN_PROGRESS
    assert current.execution_owner == "worker-current"
    assert current.execution_fence == claimed.execution_fence

    database.connection.execute(
        "UPDATE external_action_operations SET execution_lease_expires_at = ? "
        "WHERE operation_id = ?",
        (
            (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(),
            "operation-transition-lease",
        ),
    )
    database.connection.commit()
    with pytest.raises(OperationConflictError):
        repository.transition(
            "operation-transition-lease",
            ExternalActionStatus.IN_PROGRESS,
            ExternalActionStatus.RECONCILIATION_REQUIRED,
            error="expired leases still require the atomic expiry predicate",
        )

    recovered = repository.reconcile_expired_execution(
        "operation-transition-lease",
        datetime.now(timezone.utc),
        error="expired execution requires provider reconciliation",
    )
    assert recovered.status == ExternalActionStatus.RECONCILIATION_REQUIRED
    assert recovered.execution_owner is None
    assert recovered.execution_lease_expires_at is None
    database.close()
