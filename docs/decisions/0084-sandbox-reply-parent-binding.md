# ADR 0084: Bind sandbox reply operations to a durable parent snapshot

- Status: Accepted
- Date: 2026-11-29
- Scope: SQLite sandbox communication provider

## Context

The communication service and external-action adapter validate that a reply references
the persisted parent message. Those checks occur before the provider starts its
SQLite write transaction. A concurrent writer can change the parent after the adapter
reads it but before the provider records the reply effect. The provider's existing
idempotency fingerprint covers the reply message but not the parent snapshot, so a
stable operation ID could otherwise be retried against changed parent metadata.

## Decision

SQLiteSandboxCommunicationProvider.reply() now:

1. Requires a validated draft reply whose thread and in_reply_to match the supplied
   parent snapshot.
2. Starts the existing BEGIN IMMEDIATE delivery transaction.
3. Reloads the parent from communication_messages while holding the SQLite write
   lock and compares the complete persisted CommunicationMessage to the snapshot
   supplied by the adapter.
4. Stores a separate SHA-256 parent fingerprint keyed by operation ID in
   sandbox_communication_reply_parents, in the same transaction as the provider
   intent, attempt, and delivery.
5. Requires every retry or replay to present the same parent fingerprint.
6. Rejects a legacy reply operation with existing intent, attempt, or delivery rows
   but no parent fingerprint. It must not silently attach a new parent to an old
   operation.

Missing, malformed, stale, or changed parents fail before the outcome plan is called
and before any new provider attempt or delivery is recorded.

## Consequences

Confirmed NO_EFFECT attempts retain their parent binding across process restart.
A parent mutation between adapter read and provider lock acquisition is rejected
inside the provider transaction. Existing send behavior and message fingerprints are
unchanged. Legacy reply operations without a parent binding require explicit
reconciliation outside this provider path; the provider fails closed rather than
guessing. All acceptance uses synthetic messages and a no-network SQLite provider.


A two-connection service-level regression now exercises the exact read-to-provider
race: after the adapter reads the parent and claims the reply draft, a competing
BEGIN IMMEDIATE writer changes the parent. The provider waits for that writer,
then rechecks the parent under its own write lock and rejects the stale snapshot.
The operation is classified as failed, the local delivery claim is released, and
no sandbox reply intent, parent binding, attempt, or delivery is recorded.
