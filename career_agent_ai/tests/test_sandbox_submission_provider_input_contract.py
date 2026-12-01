"""Provider-boundary validation for durable sandbox application submissions."""

from __future__ import annotations

from hashlib import sha256

import pytest

from career_agent_ai.application.career.application_submission import EvidenceState
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_sandbox_submission_provider import (
    SandboxOutcome,
    SQLiteSandboxSubmissionProvider,
)

CONTENT = "Approved application artifact"
DIGEST = sha256(CONTENT.encode("utf-8")).hexdigest()
SNAPSHOT = "b" * 64


@pytest.fixture
def sandbox(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "submission-provider.sqlite"))
    provider = SQLiteSandboxSubmissionProvider(database)
    yield database, provider
    database.close()


def _assert_no_durable_attempt(database):
    for table in (
        "sandbox_submission_intents",
        "sandbox_submission_attempts",
        "sandbox_submission_ledger",
    ):
        count = database.connection.execute(
            f"SELECT COUNT(*) FROM {table}"
        ).fetchone()[0]
        assert count == 0


def _submit(provider, **overrides):
    values = {
        "operation_id": "application-submit:provider-contract",
        "job_id": "job-provider-contract",
        "application_id": "application-provider-contract",
        "artifact_content": CONTENT,
        "artifact_sha256": DIGEST,
        "candidate_snapshot_sha256": SNAPSHOT,
    }
    values.update(overrides)
    return provider.submit(**values)


def test_provider_rejects_artifact_digest_mismatch_before_any_attempt(sandbox):
    database, provider = sandbox

    with pytest.raises(ValueError, match="does not match artifact_content"):
        _submit(provider, artifact_content="Different approved artifact")

    _assert_no_durable_attempt(database)


@pytest.mark.parametrize(
    "content",
    [
        "",
        " \t\n ",
        "x" * 100_001,
        "forbidden\x00control",
        "surrogate\ud800",
    ],
)
def test_provider_rejects_invalid_artifact_before_any_attempt(sandbox, content):
    database, provider = sandbox
    digest = "0" * 64

    with pytest.raises((TypeError, ValueError)):
        _submit(provider, artifact_content=content, artifact_sha256=digest)

    _assert_no_durable_attempt(database)


@pytest.mark.parametrize(
    "field,value",
    [
        ("operation_id", ""),
        ("operation_id", "x" * 201),
        ("operation_id", "bad\nkey"),
        ("job_id", "bad\x00job"),
        ("application_id", "bad\ud800application"),
        ("application_id", None),
    ],
)
def test_provider_rejects_invalid_identifiers_before_any_attempt(sandbox, field, value):
    database, provider = sandbox

    with pytest.raises((TypeError, ValueError)):
        _submit(provider, **{field: value})

    _assert_no_durable_attempt(database)


@pytest.mark.parametrize("snapshot", ["", "not-a-digest", "g" * 64])
def test_provider_rejects_invalid_candidate_snapshot_digest_before_any_attempt(
    sandbox, snapshot
):
    database, provider = sandbox

    with pytest.raises(ValueError, match="candidate_snapshot_sha256"):
        _submit(provider, candidate_snapshot_sha256=snapshot)

    _assert_no_durable_attempt(database)


def test_provider_normalizes_artifact_and_digests_before_binding_the_intent(sandbox):
    database, provider = sandbox
    content = "  Approved\r\napplication artifact  "
    normalized = "Approved\napplication artifact"
    digest = sha256(normalized.encode("utf-8")).hexdigest()

    result = provider.submit(
        " application-submit:normalized ",
        " job-normalized ",
        " application-normalized ",
        content,
        digest.upper(),
        "B" * 64,
    )

    assert result == {
        "job_id": "job-normalized",
        "application_id": "application-normalized",
        "provider_submission_id": "fake:application-normalized",
        "artifact_sha256": digest,
        "candidate_snapshot_sha256": "b" * 64,
    }
    entry = provider.observe("application-submit:normalized")
    assert entry is not None
    assert entry.artifact_sha256 == digest
    assert entry.candidate_snapshot_sha256 == "b" * 64
    evidence = provider.verify_submission("application-submit:normalized")
    assert evidence.state == EvidenceState.PRESENT
    assert evidence.artifact_sha256 == digest
    assert evidence.candidate_snapshot_sha256 == "b" * 64
    assert len(provider.ledger_entries()) == 1
    assert provider.attempts("application-submit:normalized") == (SandboxOutcome.SUCCESS,)
    database.connection.rollback()
