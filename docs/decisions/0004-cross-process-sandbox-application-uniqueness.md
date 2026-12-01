# ADR 0004: Cross-process sandbox application uniqueness

- Status: Accepted
- Date: 2026-12-01
- Scope: SQLite sandbox application-submission provider

## Context

The sandbox submission ledger already uses a durable unique constraint on
`application_id`, while existing concurrency coverage exercises threads sharing
independent SQLite connections. The provider is also used by request-local runtimes
that may execute in separate operating-system processes. The application-level
single-effect invariant must therefore be demonstrated across process boundaries,
including callers that accidentally use different operation IDs for the same
application.

## Decision

Add a deterministic spawned-process acceptance test:

1. Both processes open independent SQLite connections and initialize the sandbox
   provider before either begins submission.
2. The first process obtains the SQLite writer reservation and pauses inside its
   scripted outcome plan, after binding its intent but before inserting the effect.
3. The second process attempts `BEGIN IMMEDIATE` while the first still owns the
   writer reservation.
4. The first process is released and commits the one provider effect.
5. The second process resumes and is rejected by the durable unique
   `application_id` constraint, even though its operation ID differs.
6. A fresh verifier confirms one ledger row, one attempt, one intent, zero replays,
   and no attempt/effect for the losing operation.

The test uses multiprocessing events and SQLite's trace callback to coordinate the
writer-lock boundary without scheduler sleeps.

## Consequences

- The application-level single-effect invariant is tested across independent OS
  processes, not only sequential calls or threads.
- A different operation ID cannot bypass the provider's durable application claim.
- The losing transaction rolls back its intent and attempt together with the failed
  effect insert.
- The test uses synthetic IDs and the no-network SQLite sandbox provider only.
- This acceptance does not claim distributed-host locking or production-provider
  idempotency semantics.
