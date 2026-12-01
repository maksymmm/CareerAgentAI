# ADR 0011: Fence career-run heartbeat renewal to an unexpired lease

## Status

Proposed; exact-head CI and independent code/security review are required before merge.

## Context

The durable career-run repository renews execution leases from a heartbeat thread
using an independent SQLite connection for file-backed databases. The renewal update
previously matched only the run ID and owner. If a worker was paused beyond its lease
TTL and no recovery worker had yet claimed the run, the old worker could renew the
expired lease and continue as though its ownership were still current.

That behavior differed from the autonomous candidate-loop repository, which refuses
to renew an expired execution claim. A stale worker must not be able to resurrect
authority after its lease has elapsed.

## Decision

A career-run heartbeat may extend a lease only when the row still names that worker,
the expiry is present, and the expiry is later than the heartbeat's captured UTC time.
SQLite `julianday()` compares valid ISO-8601 timestamps by instant, including stored
UTC offsets; malformed timestamps do not satisfy the predicate and fail closed.

The existing late-cleanup contract is preserved: if the run row has already been
deleted as a terminal run, a delayed heartbeat is a harmless no-op. If the row remains
but is unowned, expired, malformed, or owned by another worker, renewal raises
`CareerRunConflictError`.

The implementation retains the separate SQLite connection for file-backed heartbeat
threads and the existing shared connection for in-memory, single-worker execution.

## Verification

Regression tests cover active renewal on both connection paths, expired-owner
rejection without mutation, recovery by a new owner, rejection of the stale owner
after takeover, malformed expiry, and harmless renewal after terminal-row deletion.
The full Python 3.12 CI suite must pass with pytest-cov at 90% and the independent
two-decimal coverage CLI gate.

## Limits

This is single-database SQLite lease fencing. It does not claim distributed consensus
or multi-host clock synchronization. No production credentials or external provider
actions are involved.
