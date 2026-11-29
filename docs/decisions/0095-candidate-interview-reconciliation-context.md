# ADR 0095: Owner-scoped candidate interview reconciliation context

- Status: Accepted
- Date: 2026-11-29

## Context

A candidate can reach `interview_reconciliation` after a calendar provider call has an
ambiguous outcome. The existing POST resolver is version-bound and delegates evidence
verification to `SchedulingService`, but after a browser or runtime restart the
dashboard exposes only a generic instruction. It does not show the exact approved
interview and source slot that the candidate must compare with the provider.

A status-only lookup is insufficient: the pending run action, durable external-action
operation, event source snapshot, and event active-action pointer must agree before
the dashboard presents a reconciliation control.

## Decision

Add authenticated `GET /v1/candidate/runs/{run_id}/interview-reconciliation` beside
the existing version-bound POST route.

The GET implementation uses one read-only SQLite snapshot and:

1. Filters by the authenticated owner before parsing the run payload.
2. Requires the run to be waiting in `INTERVIEW_RECONCILIATION` with the expected
   pending and previously approved human-action kinds.
3. Binds the pending action to one `calendar.accept` operation in
   `RECONCILIATION_REQUIRED` and the exact six-field source snapshot.
4. Verifies the event belongs to the owner and the tracked application.
5. Requires either the unchanged source event with the matching active-operation
   pointer, or the exact version+1 accepted event with a cleared pointer. All other
   pointer/version combinations fail closed.
6. Rechecks the persisted approved event details and returns only an allowlisted
   candidate-facing event/source projection. Operation IDs, provider IDs, candidate
   IDs, and application IDs are omitted.

The dashboard validates the response against the current run state version, renders
it with text-only DOM APIs, and clears it when the run or bearer token changes.

Before opening the database, the projection rejects WAL-mode files because SQLite
may create or update the `-shm` sidecar even for URI `mode=ro`. Rollback-journal
files are opened read-only from a normalized local filesystem path and the connection
enables and verifies `PRAGMA query_only` to block temporary/attached writes. Caller
URI flags are not forwarded, so `immutable=1` cannot bypass locking or hide current
state. The projection does not checkpoint or convert the database.

The GET path does not construct writable repositories, call a provider, or mutate
SQLite. The existing POST remains the only mutation path. It continues to require
the independently observed state version and relies on `SchedulingService` to
validate provider evidence before resolving the durable operation.

## Consequences

- A candidate can inspect the exact approved interview after restart without guessing
  which event or slot is being reconciled.
- Pointerless recovery is visible only for the precise provider-applied event version;
  coherent pointer rewrites and stale source snapshots are rejected.
- The projection adds no external calendar effect and exposes no internal operation or
  provider identifiers.
- Provider evidence remains authoritative on POST; a GET projection is never approval
  and never authorizes a retry.
