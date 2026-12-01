# ADR 0122: Concurrent candidate calendar reconciliation

- **Status:** Accepted
- **Date:** 2026-12-01

## Context

Two candidate requests can independently load the same pointerless calendar action,
verify the same durable sandbox provider evidence, and reach the terminal operation
write at nearly the same time. SQLite's compare-and-swap update already guarantees
that only one request can transition the operation from reconciliation-required to
succeeded. The losing request raises OperationConflictError after the winning write
commits. If that storage-level race is not translated at the candidate scheduling
service boundary, the WSGI route can report an internal server error for an expected
concurrency conflict.

## Decision

Treat a failed external-action terminal compare-and-swap as a candidate schedule
conflict. SchedulingService.resolve_candidate_schedule_action_reconciliation wraps
OperationConflictError together with stale identity/version failures in
SchedulingOperationConflict. The candidate API therefore returns its existing
sanitized HTTP 409 schedule_action_conflict response. The durable ledger remains the
single winner-selection mechanism; no retry or provider execution is introduced.

## Verification

A spawned-process WSGI regression seeds one provider-applied pointerless reschedule,
then synchronizes two independent candidate requests immediately before the terminal
SQLite compare-and-swap. It requires exactly one HTTP 200 and one HTTP 409, one
terminal succeeded operation, one provider attempt, one durable provider effect, zero
replays, and no active action pointer. Both processes use the same temporary SQLite
file and the no-network sandbox provider.

This proves same-host SQLite process serialization for the tested configuration; it
does not claim multi-host distributed locking or power-loss durability. No production
credentials, real calendar, network provider, or live scheduling action is used.
