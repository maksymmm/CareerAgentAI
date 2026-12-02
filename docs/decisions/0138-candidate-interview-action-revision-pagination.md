# ADR 0138: Revision-fenced candidate interview-action pagination

## Status

Accepted for the candidate sandbox interview-action inbox.

## Context

The inbox combines two mutable lifecycle phases: interview approval and interview
reconciliation. A run can move between those phases, change its candidate-visible
action details, transfer ownership, or leave the inbox while a candidate is paging.
A run-ID cursor alone does not detect those changes. The first page and a later page
could otherwise describe different collection snapshots, silently omitting or
repeating work.

## Decision

- Maintain a durable monotonic revision per candidate for the interview-action inbox.
- Advance the revision transactionally when an interview action is inserted, deleted,
  changes phase/payload/version, changes run identity, or transfers ownership.
- Advance both old and new owners during an owner transfer.
- Do not advance for execution-lease heartbeat metadata, which is not part of the
  candidate-visible inbox projection.
- Read the owner revision and both bounded phase streams in one read-only SQLite
  transaction.
- Require the exact returned canonical signed-64-bit decimal revision with every
  continuation cursor.
- Return a sanitized HTTP 409 when a continuation uses a stale revision.
- Backfill existing active interview actions only during writable repository startup;
  read-only inbox discovery never creates schema or mutates storage.
- Preserve the exact cursor/revision pair after transient request failures. A stale
  cursor clears the page and requires a first-page reload.

## Consequences

Candidate pagination is a snapshot fence across requests, not merely a stable sort.
A concurrent approval, reconciliation, ownership change, or action-detail update
invalidates continuation before any stale page is returned. The browser remains
discovery-only: it still requires a fresh version-bound prompt or status refresh and
never calls a provider.

Regression coverage includes phase transitions, owner transfer, action updates,
revision overflow rollback, writable-only legacy backfill, HTTP 409 mapping,
OpenAPI pairing, browser stale-page recovery, and unchanged read-only behavior.
