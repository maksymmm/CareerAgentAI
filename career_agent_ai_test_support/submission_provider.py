"""Spawn-safe workers for cross-process sandbox provider regressions."""

from __future__ import annotations

import os

from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_sandbox_submission_provider import (
    SQLiteSandboxSubmissionProvider,
)


def concurrent_submission_process(
    database_path,
    ready_event,
    start_barrier,
    result_connection,
    operation_id,
    job_id,
    application_id,
    artifact_content,
    artifact_sha256,
    candidate_snapshot_sha256,
):
    """Submit one identical intent from an independent SQLite connection/process."""
    database = None
    try:
        database = SQLiteDatabase(database_path)
        provider = SQLiteSandboxSubmissionProvider(database)
        ready_event.set()
        start_barrier.wait(timeout=20)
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
