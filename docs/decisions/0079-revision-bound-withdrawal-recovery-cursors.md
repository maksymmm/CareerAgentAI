# ADR 0079: Revision-bound candidate employer-withdrawal recovery cursors

- Status: Accepted
- Date: 2026-11-30
- Scope: Owner-scoped candidate employer-withdrawal recovery inbox

## Context

The recovery inbox uses keyset pagination over eligible application IDs. Each
HTTP request is internally snapshot-consistent, but a status or external-action
change between requests could make an older application newly eligible after
the cursor had passed it. The next page would silently omit that recovery item.
A mutation to a later row could also make pages describe different collection
states.

## Decision

Bind each continuation cursor to a per-owner collection revision. SQLite triggers
advance that revision in the same transaction as mutations to job applications,
application-to-operation links, and application submit/withdraw external-action
records. The cursor contains a schema version, collection revision, owner digest,
and last scanned application ID. A later page reads the revision and rejects a
mismatch with a sanitized HTTP 409 `recovery_cursor_stale` response.

The browser discards a stale continuation cursor and asks the candidate to reload
from the first page. It does not automatically retry or call a provider. The
database query remains owner-first, globally bounded, and read-only.

## Consequences

- A newly eligible row below the old keyset cursor cannot be silently skipped.
- A valid, owner-bound mutation for another owner does not invalidate this owner's cursor.
- A malformed or unbound submit/withdraw operation invalidates all existing owner
  revisions conservatively because its owning candidate cannot be established safely.
- Changes to withdrawal/submission operation state also invalidate the snapshot.
- Cursor values are opaque to callers; the server validates version, owner binding,
  canonical revision and application identity.
- Existing pre-revision cursors are rejected and require a first-page reload.
- The revision table and triggers are installed idempotently by writable schema
  initializers; recovery GET remains read-only.
- This is conservative invalidation: any relevant same-owner mutation requires
  a reload, even when it would not change the visible item set.
