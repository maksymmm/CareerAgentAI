# 0088 — Owner-scoped candidate inbox and version-bound reply previews

Status: accepted

## Context

The communication service and SQLite sandbox provider can persist inbound messages and
draft replies, but the authenticated candidate surface did not expose an owner-scoped
inbox or a restart-safe preview/approval boundary for replies. A thread identifier alone
must not make a message visible to another candidate, and an approval must not survive
a change to either the persisted parent or the reply draft.

## Decision

The candidate sandbox exposes a no-network communication workflow:

- Importing an inbound message creates a synthetic sandbox record addressed to the
  authenticated candidate identity. It does not call an external provider.
- A separate owner table binds every visible message ID to exactly one candidate.
  Inbox keyset queries filter by that trusted owner row before loading message payloads.
- Reply drafts can be created only from an owned inbound parent. Their sender and
  recipient are derived by reversing the persisted parent envelope; callers cannot
  override either address.
- A reply preview stores fingerprints of the complete parent and reply snapshots.
  The candidate explicitly approves the exact fingerprint and state version.
- Preview reads are read-only and use an existing SQLite database. Parent or draft
  mutation invalidates the preview.
- Approval is a durable authorization receipt only. This unit deliberately does not
  execute a send, create a provider intent/attempt/delivery, or contact a network
  provider. Delivery remains a separate integration step.

## Consequences

The candidate can import synthetic inbox content, compose a reply, inspect the exact
parent and reply, and persist an approval that is bound to the current snapshot across
runtime restart. Foreign messages remain undiscoverable, and stale previews fail closed.

The sandbox provider stores inbound messages and drafts locally. No real inbox is read,
no real message is sent, and no production credential is used. The next step is to
connect this approval receipt to the already-hardened provider execution/reconciliation
contract after its independent review prerequisites are satisfied.
