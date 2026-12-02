# ADR 0136: Preserve recent live external-action executions

- Status: Proposed
- Date: 2026-12-02

## Context

The candidate calendar sandbox provider can execute an operation in one service
instance while a concurrent duplicate reaches another instance. Treating every
`IN_PROGRESS` row as abandoned lets the duplicate move a live operation to
`RECONCILIATION_REQUIRED` while the first provider call is still running. The
original service then cannot persist its ordinary terminal outcome, even though the
provider call may complete normally.

## Decision

Use a bounded five-minute live-execution grace in `ExternalActionService.execute`.

- If an `IN_PROGRESS` operation's durable `updated_at` is less than five minutes old,
  return the existing operation unchanged.
- Do not invoke the adapter, mutate the operation, or treat a recent row as stale on
  the duplicate path.
- If the timestamp is at least five minutes old, transition to
  `RECONCILIATION_REQUIRED` and do not call the adapter.
- Keep provider evidence reconciliation as the only path to resolve an ambiguous
  external outcome.
- Test the live case with a blocking adapter and two independent service instances;
  test the stale restart case with a timestamp older than the grace.

## Consequences

The candidate calendar concurrency regression no longer marks a recent live operation
as crashed merely because a duplicate request arrived. The duplicate observes the
same durable `IN_PROGRESS` state, while the original call can persist success. An
abandoned operation remains non-retryable and moves to evidence reconciliation after
the grace.

## Limitations and follow-up

This timestamp-only grace is not a durable owner-scoped lease, heartbeat, or fencing
token. A legitimate provider call lasting longer than five minutes may be marked
ambiguous; the system still avoids a blind second provider call and requires evidence
reconciliation. It does not claim multi-host coordination or clock-synchronization
guarantees. Replace this bounded grace with an owner-scoped lease and fencing once a
heartbeat/expiry protocol and stale-owner completion tests are available.

## Safety

Tests use synthetic operation IDs, temporary file-backed SQLite, threads, and a
blocking in-memory adapter. No production credentials, network providers, real
calendar mutations, applications, or outbound messages are used.
