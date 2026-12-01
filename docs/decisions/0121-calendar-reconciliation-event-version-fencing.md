# 0121 — Fence calendar reconciliation to exact event versions

## Status

Accepted

## Context

A durable calendar operation is prepared against one source event version. The
sandbox provider records the resulting event snapshot at exactly the next version.
After a timeout or local persistence failure, reconciliation must distinguish that
one intended transition from a later event revision that happens to retain the same
status and time slot.

Comparing only status, slot, and provider identity is insufficient: a later revision
can preserve those visible fields while no longer representing the operation's
immediate result.

## Decision

For every ambiguous calendar action, the source event version is read from the
immutable prepared payload. Reconciliation accepts the current persisted event only
at the exact source version or the immediate target version (source + 1).

When provider evidence reports a completed action, its persisted event snapshot must
also be exactly source + 1. A later or earlier provider snapshot is rejected before
the local event or external-action ledger is advanced.

A current event revision later than source + 1 is rejected even if its status, slot,
and provider event ID still match the old action. The operation remains
`reconciliation_required` for explicit investigation; reconciliation never replays
the provider call.

## Verification

Regression tests use the no-network SQLite sandbox provider and synthetic interview
events to cover:
- successful reconciliation from source version to exact source + 1;
- provider evidence rewritten to a later event version;
- a later same-slot local event revision that must not complete an older operation.

Each rejection preserves the pending operation and the single original sandbox
attempt/effect. No production credentials, live calendar, or network provider is used.
