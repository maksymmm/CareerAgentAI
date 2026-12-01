# ADR 0082: Revision-bound candidate application pagination

## Status

Proposed

## Context

The candidate application tracker exposes bounded, owner-filtered keyset pages ordered by application ID. A plain last-ID cursor is not a stable collection snapshot: while a candidate moves between pages, an application can change lifecycle status, be inserted or deleted, or change owner. With an optional status filter, those mutations can cause an item to be skipped or repeated without the client knowing that the collection changed.

The application projection is read-only and must remain so. It cannot create revision rows, install triggers, or repair schema while serving a request.

## Decision

- Maintain a durable per-owner application-list revision in a write-side SQLite table.
- Install insert, update, and delete triggers with the writable job-application repository. Seed revision rows for existing owners when the schema is initialized.
- Increment the old and new owner's revisions on an ownership transfer. A revision overflow fails the application write closed rather than changing the revision to a floating-point value.
- Encode the owner digest, collection revision, and exclusive last application ID in a canonical bounded opaque cursor.
- Read the owner revision and application page in one read-only SQLite transaction.
- Return HTTP 409 application_cursor_stale when the revision differs from the cursor. Malformed or foreign-owner cursors remain HTTP 400.
- Make the dashboard discard a stale page cursor and require a first-page reload. It never silently retries a page against a changed collection.
- Preserve the existing status filter and keyset ordering. The cursor is not an authorization credential; every request still derives owner identity from bearer authentication.

## Consequences

The application list is consistent across pages with respect to mutations of job_applications. The revision is intentionally conservative: any update to an application row invalidates that owner's cursor, including updates to fields not displayed in the list. Foreign-owner mutations do not invalidate another candidate's cursor.

The read projection performs no writes, provider calls, workflow continuation, or external actions. Existing databases receive the additive revision table and triggers when the writable application repository initializes the schema; read-only access fails closed if existing application rows have no revision metadata.

This decision covers the single-table application-list projection. Other candidate collections should adopt revision-bound cursors only when their projections span mutable tables whose changes can alter page membership or ordering.
