# ADR 0106: Cross-process sandbox submission evidence serialization

- Status: Accepted
- Date: 2026-11-30

## Context

The SQLite sandbox submission provider commits its attempt and effect atomically.
Its `verify_submission()` method obtains a SQLite writer reservation before reading,
so an in-flight submission should never be mistaken for confirmed absence. Existing
tests cover sequential evidence reads and concurrent idempotent submissions, but do
not prove the evidence lookup waits for an effect being committed by another OS process.

## Decision

Use two independently spawned processes and separate SQLite connections over one
temporary file-backed database. The writer inserts the provider ledger row and pauses
before committing. The verifier starts `verify_submission()` while that transaction
is still open.

A trace callback signals when the verifier issues `BEGIN IMMEDIATE`. The parent test
must observe that the verifier has not returned while the writer remains paused.
After the writer commits, the verifier must return exact `PRESENT` evidence matching
the job ID, application ID, provider submission ID, artifact digest and candidate
snapshot digest.

The durable ledger must contain one effect, one successful attempt and zero replays.
The provider must remain in dry-run mode.

## Regression scope

The test uses synthetic IDs and digests, temporary file-backed SQLite, spawned local
processes and the no-network `SQLiteSandboxSubmissionProvider`. It performs no network
I/O and does not create a real application.

This proves serialization for the tested local SQLite locking and filesystem
conditions. It does not prove network-provider consistency, multi-host distributed
locking, or power-loss durability.

## Next

Any future non-SQLite provider must distinguish authoritative absence from
eventual-consistency gaps: only authoritative absence may produce
`ABSENT_CONFIRMED`; inconclusive or lagging observations must produce `UNKNOWN`.
