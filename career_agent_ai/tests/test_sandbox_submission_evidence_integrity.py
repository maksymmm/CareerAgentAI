"""Integrity checks for the sandbox application's durable evidence ledger."""

from __future__ import annotations

import sqlite3

import pytest

from career_agent_ai.application.career import (
    EvidenceState,
    ReconciliationEvidenceError,
)
from career_agent_ai.application.career.application_submission import PreSubmissionError
from career_agent_ai.application.storage.sqlite_sandbox_submission_provider import (
    SandboxOutcome,
)
from career_agent_ai.tests.test_sandbox_submission_provider import (
    CONTENT,
    DIGEST,
    OP,
    SNAPSHOT,
    Stack,
    _submit_kwargs,
)

PID = "fake:application-1"


@pytest.fixture
def path(tmp_path):
    return tmp_path / "submission-evidence.sqlite"


def _ambiguous(path, outcome=SandboxOutcome.TIMEOUT_AFTER_EFFECT):
    stack = Stack(path, lambda _key, _attempt: outcome, evidence=True)
    assert stack.service.submit(OP, **_submit_kwargs()) is None
    return stack


def _tamper(path, statement, parameters=()):
    connection = sqlite3.connect(path)
    try:
        connection.execute(statement, parameters)
        connection.commit()
    finally:
        connection.close()


def _assert_invalid(stack):
    with pytest.raises(PreSubmissionError, match="Sandbox provider"):
        stack.provider.verify_submission(OP)
    with pytest.raises(PreSubmissionError, match="Sandbox provider"):
        stack.provider.observe(OP)


def test_empty_provider_state_is_authoritative_absence(path):
    stack = Stack(path, evidence=True)
    assert stack.provider.verify_submission(OP).state == EvidenceState.ABSENT_CONFIRMED
    assert stack.provider.observe(OP) is None
    assert stack.provider.attempts(OP) == ()
    stack.close()


def test_no_effect_attempt_is_authoritative_absence(path):
    stack = Stack(path, lambda _key, _attempt: SandboxOutcome.INTERRUPTED_BEFORE_EFFECT,
                  evidence=True)
    assert stack.service.submit(OP, **_submit_kwargs()) is None
    assert stack.provider.verify_submission(OP).state == EvidenceState.ABSENT_CONFIRMED
    assert stack.provider.attempts(OP) == (SandboxOutcome.INTERRUPTED_BEFORE_EFFECT,)
    assert stack.provider.ledger_entries() == ()
    stack.close()


def test_no_effect_attempt_can_be_retried_without_losing_attempt_history(path):
    stack = Stack(
        path,
        lambda _key, attempt: (
            SandboxOutcome.RETRYABLE_NO_EFFECT
            if attempt == 1
            else SandboxOutcome.SUCCESS
        ),
        evidence=True,
    )
    with pytest.raises(PreSubmissionError):
        stack.provider.submit(OP, "job-1", "application-1", CONTENT, DIGEST, SNAPSHOT)
    result = stack.provider.submit(OP, "job-1", "application-1", CONTENT, DIGEST, SNAPSHOT)
    assert result["provider_submission_id"] == PID
    assert stack.provider.attempts(OP) == (
        SandboxOutcome.RETRYABLE_NO_EFFECT,
        SandboxOutcome.SUCCESS,
    )
    assert stack.provider.verify_submission(OP).state == EvidenceState.PRESENT
    assert len(stack.provider.ledger_entries()) == 1
    stack.close()


@pytest.mark.parametrize(
    ("statement", "parameters"),
    [
        (
            "UPDATE sandbox_submission_intents SET fingerprint = ? WHERE idempotency_key = ?",
            ("a" * 64, OP),
        ),
        (
            "UPDATE sandbox_submission_ledger SET fingerprint = ? WHERE idempotency_key = ?",
            ("a" * 64, OP),
        ),
        (
            "UPDATE sandbox_submission_ledger SET artifact_sha256 = ? WHERE idempotency_key = ?",
            ("c" * 64, OP),
        ),
        (
            "UPDATE sandbox_submission_ledger SET candidate_snapshot_sha256 = ? "
            "WHERE idempotency_key = ?",
            ("d" * 64, OP),
        ),
        (
            "UPDATE sandbox_submission_ledger SET provider_submission_id = ? "
            "WHERE idempotency_key = ?",
            ("fake:other", OP),
        ),
    ],
)
def test_present_evidence_rejects_tampered_identity_and_fingerprint(
    path, statement, parameters
):
    stack = _ambiguous(path)
    _tamper(path, statement, parameters)
    _assert_invalid(stack)
    with pytest.raises(ReconciliationEvidenceError):
        stack.service.resolve_reconciliation(
            OP, submitted=True, provider_submission_id=PID
        )
    assert stack.status().value == "reconciliation_required"
    stack.close()


@pytest.mark.parametrize(
    "mutation",
    [
        "DELETE FROM sandbox_submission_attempts WHERE idempotency_key = ?",
        "UPDATE sandbox_submission_attempts SET attempt_no = 2 WHERE idempotency_key = ?",
        "UPDATE sandbox_submission_attempts SET outcome = 'no_effect' "
        "WHERE idempotency_key = ?",
    ],
)
def test_effect_requires_one_contiguous_final_effect_attempt(path, mutation):
    stack = _ambiguous(path)
    _tamper(path, mutation, (OP,))
    _assert_invalid(stack)
    stack.close()


def test_effect_cannot_be_replayed_when_its_durable_evidence_is_corrupt(path):
    stack = _ambiguous(path)
    _tamper(
        path,
        "UPDATE sandbox_submission_ledger SET artifact_sha256 = ? WHERE idempotency_key = ?",
        ("e" * 64, OP),
    )
    with pytest.raises(PreSubmissionError):
        stack.provider.submit(OP, "job-1", "application-1", CONTENT, DIGEST, SNAPSHOT)
    raw = sqlite3.connect(path)
    try:
        assert raw.execute(
            "SELECT replays FROM sandbox_submission_ledger WHERE idempotency_key = ?",
            (OP,),
        ).fetchone()[0] == 0
    finally:
        raw.close()
    stack.close()


def test_effect_outcome_without_effect_row_is_not_reported_as_absent(path):
    stack = _ambiguous(path)
    _tamper(path, "DELETE FROM sandbox_submission_ledger WHERE idempotency_key = ?", (OP,))
    _assert_invalid(stack)
    stack.close()


def test_orphan_effect_or_attempt_rows_fail_closed(path):
    stack = _ambiguous(path)
    _tamper(path, "DELETE FROM sandbox_submission_intents WHERE idempotency_key = ?", (OP,))
    _assert_invalid(stack)
    with pytest.raises(PreSubmissionError):
        stack.provider.ledger_entries()
    stack.close()


def test_orphan_attempts_without_intent_are_not_adopted_by_a_new_submit(path):
    stack = Stack(path, evidence=True)
    _tamper(
        path,
        "INSERT INTO sandbox_submission_attempts(idempotency_key, attempt_no, outcome) "
        "VALUES (?, 1, ?)",
        (OP, SandboxOutcome.SUCCESS.value),
    )
    with pytest.raises(PreSubmissionError):
        stack.provider.submit(OP, "job-1", "application-1", CONTENT, DIGEST, SNAPSHOT)
    raw = sqlite3.connect(path)
    try:
        assert raw.execute(
            "SELECT COUNT(*) FROM sandbox_submission_intents WHERE idempotency_key = ?",
            (OP,),
        ).fetchone()[0] == 0
    finally:
        raw.close()
    stack.close()


def test_intent_without_attempts_is_not_treated_as_confirmed_absence(path):
    stack = _ambiguous(path)
    _tamper(path, "DELETE FROM sandbox_submission_ledger WHERE idempotency_key = ?", (OP,))
    _tamper(path, "DELETE FROM sandbox_submission_attempts WHERE idempotency_key = ?", (OP,))
    _assert_invalid(stack)
    stack.close()


def test_two_effect_producing_attempts_are_rejected(path):
    stack = Stack(
        path,
        lambda _key, attempt: (
            SandboxOutcome.NO_EFFECT if attempt == 1 else SandboxOutcome.SUCCESS
        ),
        evidence=True,
    )
    with pytest.raises(PreSubmissionError):
        stack.provider.submit(OP, "job-1", "application-1", CONTENT, DIGEST, SNAPSHOT)
    stack.provider.submit(OP, "job-1", "application-1", CONTENT, DIGEST, SNAPSHOT)
    _tamper(
        path,
        "UPDATE sandbox_submission_attempts SET outcome = 'success' "
        "WHERE idempotency_key = ? AND attempt_no = 1",
        (OP,),
    )
    _assert_invalid(stack)
    stack.close()


def test_negative_replay_counter_is_rejected_even_if_sqlite_checks_were_bypassed(path):
    stack = _ambiguous(path)
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA ignore_check_constraints = ON")
        connection.execute(
            "UPDATE sandbox_submission_ledger SET replays = -1 WHERE idempotency_key = ?",
            (OP,),
        )
        connection.commit()
    finally:
        connection.close()
    _assert_invalid(stack)
    stack.close()
