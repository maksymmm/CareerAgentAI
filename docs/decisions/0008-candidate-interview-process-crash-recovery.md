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

On restart, the existing `continue_run` entry point must recognize the durable
`in_progress` operation and move it to `reconciliation_required` without invoking
the calendar adapter again. The candidate then resolves the same operation through
the authenticated, owner-scoped interview-reconciliation route. Completion requires
the provider's matching durable event evidence; a contradictory no-effect claim is
rejected.

The regression uses a spawned OS process and `os._exit` immediately after the
no-network SQLite sandbox provider commits the calendar effect. The test expires only
the abandoned lease in its temporary database, restarts the candidate runtime, calls
the published `/continue` route, rejects a false no-effect claim, and completes the
same operation from matching `PRESENT` evidence.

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
