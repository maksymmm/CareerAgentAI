# ADR 0114: Pointerless candidate reschedule recovery

- **Status:** Accepted
- **Date:** 2026-12-01

## Context

The candidate schedule-action workflow already reconciles active-pointer calendar
actions and recovers pointerless accepts after the provider effect and event transition
commit but the terminal operation write fails. A reschedule can fail in the same window:
the event has moved to its exact target slot and version + 1, the active pointer is
cleared, and the durable operation remains reconciliation-required. Without a narrowly
bound discovery path, the candidate cannot safely complete that recovery after reload.

## Decision

- Discover pointerless reschedule operations only when exactly one
  `calendar.reschedule` operation is reconciliation-required for the authenticated
  owner/event and immediately preceding source version.
- Require the event to be `reschedule_requested` at source version + 1 with the exact
  target slot persisted in the operation payload.
- Reconstruct the original source event snapshot and target interval for the candidate;
  keep operation, provider, application, and owner identifiers private.
- Reconcile only after the operation fingerprint, owner, event, source version,
  source snapshot, target slot, and PRESENT no-network SQLite sandbox provider evidence
  all match.
- Recheck the event version and absence of a new active action after evidence lookup.
- Keep duplicate, in-progress, malformed, stale, mismatched, and foreign operations
  fail-closed. Never replay the provider.

## Consequences

The candidate recovery inbox can surface the exact reschedule that already happened
without treating a missing pointer as proof of absence. Reconciliation only finalizes
the durable operation; it does not perform another calendar write. Regression tests
cover successful recovery, duplicate and in-progress ambiguity, version races, active
pointer reappearance during evidence lookup, read-only discovery, and bounded index
selection.

This proves the local no-network SQLite sandbox boundary. It is not a claim about
remote provider durability, host power loss, or multi-host distributed locking.
