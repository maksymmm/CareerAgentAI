# ADR 0095: Revision-fenced candidate schedule-action pagination

## Status

Accepted for the candidate sandbox recovery inbox.

## Context

The schedule-action inbox uses event-ID keyset pagination, but the projected row also
contains the external operation status and prepared payload. Those fields can change
without changing the scheduling event. A page boundary based only on event ID can
therefore skip or repeat a candidate-visible action when an operation moves from
`in_progress` to `reconciliation_required`, its active claim is created or released,
or its event changes ownership or visible state between requests.

## Decision

- Maintain a durable monotonic revision per candidate for the schedule-action collection.
- Advance the revision transactionally for active-pointer changes and candidate-visible
  event changes, including both sides of an owner transfer.
- Advance it when an active operation's action type, status, identity, or prepared
  payload changes.
- Read the owner revision and bounded action page in one read-only SQLite transaction.
- Require the exact returned decimal revision alongside every continuation cursor.
- Return a sanitized HTTP 409 when a continuation uses a stale revision.
- Backfill existing active claims only during writable repository initialization.
  The read-only projection never creates or migrates schema.
- Preserve the full signed 64-bit SQLite range as a canonical decimal string for
  browser clients.

## Consequences

The candidate cannot silently continue across a changed recovery collection. The
dashboard discards a stale continuation and requires a first-page reload, while a
transient network failure preserves the exact cursor/revision pair for retry.
Revision overflow aborts the underlying mutation rather than wrapping or silently
weakening the fence. Discovery remains owner-scoped, read-only, and provider-free;
it never executes, retries, or reconciles a calendar action.

Regression tests cover operation-status changes between pages, legacy backfill,
revision overflow, HTTP/OpenAPI validation, browser stale-page recovery, and unchanged
database bytes during projection.
