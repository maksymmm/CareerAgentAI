"""Spawn-safe workers for cross-process submission evidence regressions."""

from __future__ import annotations

import os

from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_sandbox_submission_provider import (
    SQLiteSandboxSubmissionProvider,
)


class _PausingSQLiteSandboxSubmissionProvider(SQLiteSandboxSubmissionProvider):
    """Hold the writer transaction after inserting an effect but before commit."""

    def __init__(self, database, effect_inserted_event, release_event):
        self._effect_inserted_event = effect_inserted_event
        self._release_event = release_event
        super().__init__(database)

    def _insert_effect(
        self,
        operation_id,
        fingerprint,
        job_id,
        application_id,
        artifact_sha256,
        candidate_snapshot_sha256,
    ):
        super()._insert_effect(
            operation_id,
            fingerprint,
            job_id,
            application_id,
            artifact_sha256,
            candidate_snapshot_sha256,
        )
        self._effect_inserted_event.set()
        if not self._release_event.wait(timeout=20):
            raise TimeoutError("test writer was not released before its deadline")


def submit_with_uncommitted_effect_process(
    database_path,
    ready_event,
    start_event,
    effect_inserted_event,
    release_event,
    result_connection,
    operation_id,
    job_id,
    application_id,
    artifact_content,
    artifact_sha256,
    candidate_snapshot_sha256,
):
    """Insert a provider effect and pause while its SQLite transaction is uncommitted."""
    database = None
    try:
        database = SQLiteDatabase(str(database_path))
        provider = _PausingSQLiteSandboxSubmissionProvider(
            database, effect_inserted_event, release_event
        )
        ready_event.set()
        if not start_event.wait(timeout=20):
            raise TimeoutError("test writer was not started")
        result = provider.submit(
            operation_id,
            job_id,
            application_id,
            artifact_content,
            artifact_sha256,
            candidate_snapshot_sha256,
        )
        result_connection.send(
            {
                "pid": os.getpid(),
                "result": dict(result),
                "is_dry_run": provider.is_dry_run,
            }
        )
    except BaseException as exc:
        result_connection.send({"error": f"{type(exc).__name__}: {exc}"})
        raise
    finally:
        if database is not None:
            database.close()
        result_connection.close()


def verify_submission_process(
    database_path,
    ready_event,
    start_event,
    begin_attempted_event,
    result_connection,
    operation_id,
):
    """Verify one key in a separate process and expose the BEGIN lock boundary."""
    database = None
    try:
        database = SQLiteDatabase(str(database_path))
        provider = SQLiteSandboxSubmissionProvider(database)

        def trace(statement):
            if statement.strip().upper().startswith("BEGIN IMMEDIATE"):
                begin_attempted_event.set()

        database.connection.set_trace_callback(trace)
        ready_event.set()
        if not start_event.wait(timeout=20):
            raise TimeoutError("test verifier was not started")
        evidence = provider.verify_submission(operation_id)
        result_connection.send(
            {
                "pid": os.getpid(),
                "state": evidence.state.value,
                "job_id": evidence.job_id,
                "application_id": evidence.application_id,
                "provider_submission_id": evidence.provider_submission_id,
                "artifact_sha256": evidence.artifact_sha256,
                "candidate_snapshot_sha256": evidence.candidate_snapshot_sha256,
            }
        )
    except BaseException as exc:
        result_connection.send({"error": f"{type(exc).__name__}: {exc}"})
        raise
    finally:
        if database is not None:
            database.close()
        result_connection.close()
