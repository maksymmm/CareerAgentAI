# ADR 0093: Candidate-safe discovery of active schedule actions

## Status

Accepted for the candidate sandbox scheduling workflow.

## Context

The candidate schedule projection is intentionally read-only and hides provider IDs,
application IDs, and active action claims. That is appropriate for ordinary event
browsing, but after a browser reload a candidate cannot tell whether an accepted,
declined, or reschedule request still has an active durable calendar operation.

## Decision

Add an authenticated, bounded `GET /v1/candidate/schedule-actions` projection.
The query filters by the authenticated owner and non-null active-action pointer in
SQLite before loading any operation payload. Event and operation rows are read in one
SQLite snapshot. The projection validates the exact operation type and active `in_progress`/`reconciliation_required` lifecycle,
active pointer, event version/source slot, and reschedule target. Only candidate-safe
event/target fields and a coarse action status are returned.

A partial index on `(candidate_id, event_id, active_action_operation_id)` for rows
with an active pointer bounds the keyset range scan. The read-only path never creates
or migrates storage. It never calls a calendar provider, changes a claim, or retries an
operation.

## Consequences

- Candidate ownership is enforced in SQL before parsing operation payloads.
- Stale, malformed, mismatched, terminal, or unknown operation bindings fail closed.
- Duplicate JSON members, non-finite constants, oversized payloads, and excessive
  structural nesting are rejected.
- Operation IDs, provider event IDs, application IDs, and owner IDs remain private.
- Discovery is not approval and does not authorize reconciliation or execution.
- Tests use synthetic SQLite state only; no real calendar or production credential is used.
