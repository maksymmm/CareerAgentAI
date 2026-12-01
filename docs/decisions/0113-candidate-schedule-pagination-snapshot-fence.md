# ADR 0113: Revision-fenced candidate schedule pagination

## Status

Proposed.

## Context

The candidate schedule list is a bounded keyset projection ordered by event ID and may
optionally filter by lifecycle status. A plain event-ID cursor does not identify the
collection snapshot from which it was issued. If an event changes status, is inserted,
deleted, or transferred between owners after page one, later pages can silently omit
or repeat rows while still satisfying keyset ordering.

## Decision

Maintain a durable revision per candidate in `candidate_schedule_revisions`. Writable
`SQLiteSchedulingRepository` startup seeds legacy owners and installs transactional
triggers for insert, delete, visible event changes, and owner transfer. A transfer
advances both the previous and new owner's revisions. Non-visible provider/application
metadata changes do not advance the schedule-list revision.

The read-only candidate projection starts one SQLite read transaction, reads the
authenticated owner's revision, compares it with the revision paired with any
exclusive cursor, and reads the bounded page in the same snapshot. The response
returns the revision as a canonical decimal string to preserve the full signed
64-bit SQLite range in JavaScript. Subsequent requests must supply both `after` and
the exact preceding `revision`. A mismatch returns HTTP 409
`schedule_cursor_stale`; the client clears the old page state and requires an
explicit first-page reload.

Revision overflow fails closed through the SQLite integer/check constraint. The
read-only projection never migrates or writes schema.

## Consequences

- Concurrent membership or visible-state changes cannot silently splice pages from
  different owner collection snapshots.
- Status-filter membership is protected by the same owner revision.
- Ownership transfer invalidates cursors for both owners.
- Provider identifiers remain omitted and no calendar provider is invoked.
- The browser must retain the returned revision only for the current pagination
  sequence and discard it when the token or filter changes.
- This is a same-database snapshot guarantee, not a distributed multi-host cursor
  lease or a promise that the collection remains unchanged after a page is returned.

## Verification

Regression coverage includes owner revision increments, non-visible metadata no-op,
owner transfer, deletion, signed-64-bit overflow, stale filtered-page rejection,
HTTP 409 mapping, canonical query pairing, OpenAPI schema, browser request binding,
and read-only byte stability.
