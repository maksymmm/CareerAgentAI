# ADR 0055: Recover provider-applied candidate declines after pointer clearance

- Status: Accepted
- Date: 2026-11-28
- Scope: Candidate-approved interview decline recovery in the SQLite sandbox

## Context

A candidate decline spans the sandbox provider effect, the scheduling event transition,
and the external-action ledger's terminal status. The provider and event transition can
commit before the external-action operation is marked succeeded. The event transition
clears its active-action pointer, while the operation can remain
`reconciliation_required`. A strict pointer-only pending lookup then hides a real
provider-applied action after restart.

## Decision

Allow pointerless pending recovery only when all of the following hold:

- exactly one ambiguous decline row is discoverable for the owner and event;
- its deterministic operation ID binds the authenticated candidate, event, and
  immediately preceding source event version;
- the full source snapshot is present and well-typed;
- the source slot and timezone still match the current event; and
- the current event is exactly source version plus one with status `declined`.

A later version is not accepted even if it returns to the same slot. A pointerless
operation is never replayed by discovery. Reconciliation remains subject to independent
provider evidence; a `PRESENT` observation is required to confirm completion, and an
`ABSENT_CONFIRMED` observation cannot undo an already-committed decline.

## Consequences

- Browser/runtime restart can rediscover a provider-applied decline whose pointer was
  cleared before terminal ledger persistence.
- Coherent operation-ID or payload rebinding fails closed.
- The exact version fence prevents an old intent from being attached to a later
  same-slot event state.
- Pending discovery never invokes or replays the provider. If the operation is still
  IN_PROGRESS, the existing restart path may durably classify it as
  RECONCILIATION_REQUIRED before exposing reconciliation controls.
- Tests use synthetic interview data, temporary SQLite, and the no-network sandbox
  calendar provider only.


## Live provider-call recovery grace

A pending GET must never reclassify a live provider call. The operation's durable
`updated_at` timestamp starts a 300-second grace period, matching the shared
external-action recovery policy. During that period the read-only projection returns
`outcome: in_progress`; after it expires, the projection returns `outcome: pending`
but still does not write. The explicit reconciliation POST performs a compare-and-swap
transition from `in_progress` to `reconciliation_required` only after the grace
period, then validates the candidate's independent provider evidence.

Future timestamps are treated as live. Malformed or timezone-naive timestamps fail
closed. Tests prove that recent operations cannot be reconciled, stale operations are
projected without database changes, and a confirmed no-effect result permits only the
same durable operation to be explicitly retried.
