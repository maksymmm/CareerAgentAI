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
immutable prepared payload. Reconciliation accepts the current persisted event at
the exact source version or immediate target version (source + 1). A narrowly
defined source + 2 checkpoint is also accepted only when completed provider evidence
proves that the same provider event ID was already attached by a previous
reconciliation attempt before its terminal ledger write failed. The provenance is
not inferred from event fields: `attach_provider_event_id` atomically advances the
event and inserts an immutable `scheduling_provider_id_checkpoints` row bound to
event ID, operation ID, provider ID, source version, and attached version. This
preserves restart recovery without accepting a later revision that merely copies
the same visible status, slot, and provider ID.

When provider evidence reports a completed action, its persisted event snapshot must
be exactly source + 1. A later or earlier provider snapshot is rejected before the
local event or external-action ledger is advanced.

Any later current event revision is rejected unless the exact immutable checkpoint
row matches the operation, event, provider ID, source version, and attached version,
and the current provider ID matches the verified evidence. Status/slot/provider-ID
equality alone is insufficient. The checkpoint row is written in the same SQLite
transaction as the provider-ID attachment and is immutable. The operation remains
`reconciliation_required` for explicit investigation; reconciliation never replays
the provider call.

## Verification

Regression tests use the no-network SQLite sandbox provider and synthetic interview
events to cover:
- successful reconciliation from source version to exact source + 1;
- provider evidence rewritten to a later event version;
- a later same-slot local event revision that copies the provider ID but has no
  operation-bound checkpoint;
- restart retry after the checkpoint and event attachment commit but the terminal
  ledger write fails.

Each rejection preserves the pending operation and the single original sandbox
attempt/effect. The attachment-checkpoint retry completes the existing operation
without another provider attempt. No production credentials, live calendar, or
network provider is used.
