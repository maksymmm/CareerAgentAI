# ADR 0116: Prove single-winner sandbox application submission across processes

- Status: Accepted
- Date: 2026-12-01
- Scope: SQLite sandbox application-submission concurrency

## Context

The external-action service and SQLite sandbox submission provider already protect a
stable operation ID with durable compare-and-swap state and provider-side idempotency.
Thread-level tests do not prove that independent OS processes sharing the same
file-backed database observe the same live execution claim. A duplicate process must
not mistake a still-running provider call for a crashed operation and must not invoke
the provider a second time.

## Decision

Add a spawned-process acceptance test using one file-backed SQLite database:

1. Both processes open their own runtime, repository and provider connections before
   either begins execution.
2. The first process commits the external-action in_progress claim and is held inside
   its provider outcome plan while the provider transaction is active.
3. The second process starts only after that live provider call is observable. It must
   return the fresh in_progress operation without invoking its own provider plan.
4. The first process is released and completes the approved submission.
5. The parent verifies one durable attempt, one provider effect, zero replays and a
   terminal succeeded operation.

The test uses Python's spawn start method and explicit process events; it does not
depend on scheduler timing or a sleep-based race.

## Consequences

- The live-claim grace behavior is verified across independent OS processes.
- The second process cannot steal a live operation or create a second provider effect.
- The provider-side idempotency ledger remains the final durable single-effect check.
- The test uses synthetic IDs and the no-network SQLite sandbox provider only.
- This acceptance does not claim distributed-provider semantics, power-loss durability,
  or correctness for remote adapters without their own idempotency/evidence contract.
