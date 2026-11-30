# ADR 0105: Cross-process sandbox application-submission idempotency

- Status: Accepted
- Date: 2026-11-30

## Context

The durable SQLite sandbox submission provider already serializes same-key submissions
with `BEGIN IMMEDIATE`, and an in-process threaded regression proves one effect for
two callers. That test does not prove the same idempotency boundary across independent
operating-system processes, each with its own SQLite connection and provider instance.

## Decision

Use the `spawn` multiprocessing context and two fresh provider instances over one
temporary file-backed SQLite database. Initialize each connection before a shared
three-party barrier releases both workers to submit the exact same operation key and
intent concurrently.

Both workers must receive the same successful provider result. The durable ledger
must contain exactly one entry with `replays == 1`, and the attempt ledger must contain
exactly one `SUCCESS` attempt. The provider must report `is_dry_run == True`.

## Regression scope

The test uses synthetic job/application IDs, a fixed non-secret artifact digest,
temporary SQLite, independent process IDs and the no-network SQLite sandbox provider.
No external provider, production credential, real application or outbound submission
is used.

This proves process-level serialization on the tested local SQLite database. It does
not claim multi-host distributed locking or network-provider idempotency.

## Next

Add a complementary cross-process evidence-verification regression: while one process
holds the submission writer transaction before committing its effect, a second
process must not report `ABSENT_CONFIRMED` from the provider evidence API.
