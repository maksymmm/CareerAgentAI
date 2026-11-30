# ADR 0104: Reject stale pointerless candidate accept snapshots across processes

- Status: Accepted
- Date: 2026-11-30

## Context

A pointerless `calendar.accept` operation can remain in
`reconciliation_required` after the sandbox provider effect and accepted event
transition commit but the terminal operation write fails. The candidate recovery
inbox reconstructs the original source snapshot from the durable operation payload.
A candidate may load that snapshot in one process while another process changes the
event before the candidate submits reconciliation.

A stale candidate confirmation must not finalize an operation against a newer event
version, invoke provider evidence or execution against a different snapshot, or expose
backend exception details.

## Decision

Keep reconciliation bound to the exact source event version and action fingerprint.
If another process advances the event after discovery, the stale POST returns the
existing sanitized HTTP 409 contract:

```json
{"error":"schedule_action_conflict"}
```

The client must reload owner-scoped state. The stale pointerless recovery item is no
longer projected when the current event no longer matches the exact source-version-plus-one
target. The durable ambiguous operation is retained; this path does not replay or
silently mark the provider effect successful.

## Regression evidence

A spawned OS process advances the accepted event from version 2 to version 3 after
the candidate reads the version-1 source snapshot. The authenticated WSGI route must
return the sanitized 409, the refreshed recovery collection must omit the stale item,
and the event detail must expose version 3. SQLite assertions require the operation
to remain `reconciliation_required`, the active pointer to remain clear, and the
sandbox ledger to retain one attempt, one effect and zero replays.

The test uses synthetic IDs, temporary file-backed SQLite and the no-network sandbox
calendar provider. It does not claim power-loss durability or distributed-storage
semantics.
