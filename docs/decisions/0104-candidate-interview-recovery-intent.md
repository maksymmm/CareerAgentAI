# ADR 0104: Owner-scoped candidate interview recovery intent

- Status: Proposed
- Date: 2026-11-30

## Context

The candidate run status projection already survives browser reload, and the
interview-reconciliation POST already requires the observed run state version.
However, the ordinary approval-prompt endpoint intentionally rejects reconciliation
actions. After a reload, the dashboard could enable the provider-evidence controls
from phase/status alone without restoring the exact interview intent the candidate
previously approved.

## Decision

Add an authenticated GET recovery projection for a run awaiting
`RECONCILE_INTERVIEW_RESPONSE`. The projection:

- filters by trusted owner metadata before parsing the serialized run;
- validates the persisted run version, reconciliation phase, pending action,
  deterministic internal interview-operation identity and approved interview snapshot;
- cross-checks the pending action's event/employer/date/time/timezone against the
  approved snapshot and the run's scheduled event;
- returns only the approved event fields, run ID, action kind and current run version;
- never returns the internal operation ID, provider event ID, candidate profile,
  private action payload or provider evidence;
- uses read-only SQLite access and performs no provider lookup or durable mutation.

The browser loads this snapshot only after an authenticated status read. It validates
the exact response shape, approved event fields and equality with the observed run
version before enabling the existing reconciliation controls. Any stale, malformed
or unavailable response fails closed and requires a fresh status read.

The existing POST remains the only reconciliation mutation and continues to require
the expected run state version plus independently verified provider evidence.

## Consequences

- A candidate can inspect the exact approved interview intent after browser reload.
- Stale status/recovery races cannot enable evidence controls for a different run
  version.
- Recovery discovery remains read-only and provider-free.
- The returned event is the approved source snapshot, not proof that the provider
  completed the action; provider evidence remains authoritative.

This ADR does not claim power-loss durability or enable live calendar integration.
