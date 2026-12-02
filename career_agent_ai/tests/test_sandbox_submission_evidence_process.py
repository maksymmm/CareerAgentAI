from __future__ import annotations

import hashlib
import multiprocessing
from queue import Empty

import pytest

from career_agent_ai.application.career.application_submission import (
    EvidenceState,
    PreSubmissionError,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_sandbox_submission_provider import (
    SandboxOutcome,
    SQLiteSandboxSubmissionProvider,
    always,
)


def _observe_valid_evidence_worker(
    database_path: str,
    operation_id: str,
    barrier,
    ready,
    results,
) -> None:
    """Open a fresh provider in a spawned process and observe one durable key."""
    database = SQLiteDatabase(database_path)
    ready_sent = False
    try:
        provider = SQLiteSandboxSubmissionProvider(database)
        ready.put(("ready", None))
        ready_sent = True
        barrier.wait(timeout=30)

        evidence = provider.verify_submission(operation_id)
        attempts = tuple(outcome.value for outcome in provider.attempts(operation_id))
        entries = tuple(
            (
                entry.idempotency_key,
                entry.job_id,
                entry.application_id,
                entry.artifact_sha256,
                entry.candidate_snapshot_sha256,
                entry.provider_submission_id,
                entry.replays,
            )
            for entry in provider.ledger_entries()
        )
        results.put(
            (
                "ok",
                (
                    evidence.state.value,
                    evidence.job_id,
                    evidence.application_id,
                    evidence.provider_submission_id,
                    evidence.artifact_sha256,
                    evidence.candidate_snapshot_sha256,
                    attempts,
                    entries,
                ),
            )
        )
    except BaseException as exc:
        if not ready_sent:
            ready.put(("error", f"{type(exc).__name__}: {exc}"))
        results.put(("error", f"{type(exc).__name__}: {exc}"))
        raise
    finally:
        database.close()


def _seed_evidence(
    database_path: str,
    operation_id: str,
    outcome: SandboxOutcome,
) -> tuple[str, str, str, str, str]:
    job_id = "valid-evidence-process-job"
    application_id = f"valid-evidence-process-{operation_id}"
    artifact_content = "Candidate-approved application artifact."
    artifact_digest = hashlib.sha256(artifact_content.encode("utf-8")).hexdigest()
    candidate_snapshot_digest = hashlib.sha256(
        b"candidate snapshot approved for this application"
    ).hexdigest()

    database = SQLiteDatabase(database_path)
    try:
        provider = SQLiteSandboxSubmissionProvider(database, plan=always(outcome))
        if outcome == SandboxOutcome.TIMEOUT_AFTER_EFFECT:
            with pytest.raises(TimeoutError):
                provider.submit(
                    operation_id,
                    job_id,
                    application_id,
                    artifact_content,
                    artifact_digest,
                    candidate_snapshot_digest,
                )
        else:
            assert outcome in {
                SandboxOutcome.NO_EFFECT,
                SandboxOutcome.RETRYABLE_NO_EFFECT,
                SandboxOutcome.INTERRUPTED_BEFORE_EFFECT,
            }
            expected_error = (
                ConnectionError
                if outcome == SandboxOutcome.INTERRUPTED_BEFORE_EFFECT
                else PreSubmissionError
            )
            with pytest.raises(expected_error):
                provider.submit(
                    operation_id,
                    job_id,
                    application_id,
                    artifact_content,
                    artifact_digest,
                    candidate_snapshot_digest,
                )
    finally:
        database.close()

    return (
        job_id,
        application_id,
        artifact_digest,
        candidate_snapshot_digest,
        f"fake:{application_id}",
    )


def _assert_spawned_observations(
    database_path: str,
    operation_id: str,
    expected: tuple[object, ...],
) -> None:
    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(2)
    ready = context.Queue()
    results = context.Queue()
    processes = [
        context.Process(
            target=_observe_valid_evidence_worker,
            args=(database_path, operation_id, barrier, ready, results),
        )
        for _ in range(2)
    ]
    try:
        for process in processes:
            process.start()

        readiness = [ready.get(timeout=20) for _ in processes]
        assert readiness == [("ready", None), ("ready", None)]

        for process in processes:
            process.join(timeout=45)
        for process in processes:
            if process.is_alive():
                process.terminate()
                process.join(timeout=5)

        assert [process.exitcode for process in processes] == [0, 0]
        observations = [results.get(timeout=5) for _ in processes]
        assert observations == [("ok", expected), ("ok", expected)]
    except Empty:
        pytest.fail("A spawned provider observer did not return its result.")
    finally:
        for process in processes:
            if process.is_alive():
                process.terminate()
                process.join(timeout=5)
        ready.close()
        ready.join_thread()
        results.close()
        results.join_thread()


@pytest.mark.parametrize(
    ("outcome", "expected_state", "has_effect"),
    [
        pytest.param(
            SandboxOutcome.TIMEOUT_AFTER_EFFECT,
            EvidenceState.PRESENT,
            True,
            id="present-after-timeout",
        ),
        pytest.param(
            SandboxOutcome.NO_EFFECT,
            EvidenceState.ABSENT_CONFIRMED,
            False,
            id="confirmed-absence-after-no-effect",
        ),
    ],
)
def test_valid_application_evidence_is_stable_across_spawned_processes(
    tmp_path,
    outcome: SandboxOutcome,
    expected_state: EvidenceState,
    has_effect: bool,
) -> None:
    """Independent restarted providers agree without adding attempts or replays."""
    database_path = str(tmp_path / f"valid-{expected_state.value}.sqlite")
    operation_id = f"valid-evidence-{expected_state.value}"
    (
        job_id,
        application_id,
        artifact_digest,
        candidate_snapshot_digest,
        provider_submission_id,
    ) = _seed_evidence(database_path, operation_id, outcome)

    expected_entries = (
        (
            operation_id,
            job_id,
            application_id,
            artifact_digest,
            candidate_snapshot_digest,
            provider_submission_id,
            0,
        ),
    ) if has_effect else ()
    expected_identity = (
        (
            job_id,
            application_id,
            provider_submission_id,
            artifact_digest,
            candidate_snapshot_digest,
        )
        if has_effect
        else (None, None, None, None, None)
    )
    expected = (
        expected_state.value,
        *expected_identity,
        (outcome.value,),
        expected_entries,
    )

    _assert_spawned_observations(database_path, operation_id, expected)

    database = SQLiteDatabase(database_path)
    try:
        assert database.connection.execute(
            "SELECT COUNT(*) FROM sandbox_submission_intents"
        ).fetchone() == (1,)
        assert database.connection.execute(
            "SELECT attempt_no, outcome FROM sandbox_submission_attempts "
            "WHERE idempotency_key = ? ORDER BY attempt_no",
            (operation_id,),
        ).fetchall() == [(1, outcome.value)]
        ledger = database.connection.execute(
            "SELECT COUNT(*), COALESCE(MAX(replays), 0) "
            "FROM sandbox_submission_ledger"
        ).fetchone()
        assert ledger == ((1, 0) if has_effect else (0, 0))
    finally:
        database.close()
