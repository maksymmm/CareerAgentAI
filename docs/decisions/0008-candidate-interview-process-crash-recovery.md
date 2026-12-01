# ADR 0008: Recover candidate interview acceptance after a process crash

## Status

Proposed; exact-head CI and independent review are required before merge.

## Context

The candidate loop persists interview approval and the calendar operation intent before
calling the provider. A process can terminate after the sandbox provider has committed
its calendar effect but before the external-action operation reaches a terminal state
or the loop snapshot advances. In that window the durable operation remains
`in_progress`, the schedule event retains its action claim, and the approved loop
remains in `interview_accept`.

Blindly invoking the provider again would risk a duplicate calendar action. Treating
the event as absent would also be unsafe because the provider effect may already be
durable.

## Decision

An `in_progress` operation remains live for a bounded five-minute grace period so a
concurrent duplicate cannot mark an active provider call ambiguous. Once its
`updated_at` is older than that grace, the existing `continue_run` entry point moves
the operation to `reconciliation_required` without invoking the calendar adapter
again. Candidate execution leases are longer than the grace, so restart recovery can
reclaim the abandoned run lease and safely reconcile the stale operation. The candidate
then resolves the same operation through the authenticated, owner-scoped
interview-reconciliation route. Completion requires matching durable provider event
evidence; a contradictory no-effect claim is rejected.

The regression uses a spawned OS process and `os._exit` immediately after the
no-network SQLite sandbox provider commits the calendar effect. The test expires the
abandoned run lease and ages the operation timestamp only in its temporary database,
restarts the candidate runtime, calls the published `/continue` route, rejects a false
no-effect claim, and completes the same operation from matching `PRESENT` evidence.
A separate deterministic concurrency regression holds one provider call open while a
second service observes the same operation; the second invocation must leave the live
operation in progress and must not invoke its own adapter.

## Consequences

- A committed calendar effect is not replayed after process death.
- The operation ID and human approval survive the restart.
- The event claim is released only after evidence-backed reconciliation.
- The final workflow has one provider attempt, one durable effect and zero replays.
- The recovery boundary is exercised through the candidate HTTP API, not private
  loop methods.

## Limits

This decision and regression cover the local file-backed SQLite sandbox on the tested
filesystem. They do not establish multi-host distributed locking, remote calendar
provider consistency, production credentials, or power-loss durability beyond the
SQLite commit semantics used by the test. No real calendar is contacted or modified.
