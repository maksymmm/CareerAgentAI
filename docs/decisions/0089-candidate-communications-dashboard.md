# 0089 — Candidate communications dashboard approval flow

Status: accepted

## Context

The authenticated candidate communication API now supports synthetic inbound import,
owner-scoped inbox pagination, reply drafts, exact parent/reply previews, and a durable
version-bound approval receipt. Without a candidate-facing interface, the workflow
cannot be completed or inspected without manually constructing API requests. The
existing static candidate sandbox is the established no-network browser surface.

## Decision

Extend the existing candidate sandbox dashboard with a Messages section:

- Import only synthetic inbound records. The recipient is assigned by the authenticated
  server identity and is not an editable client field.
- Render bounded owner-scoped inbox pages from validated allowlisted message snapshots.
- Allow reply composition only after selecting an owned inbound parent.
- Display the exact parent and reply snapshots before approval.
- Allow loading a saved preview from an inbox draft so the state survives browser reload.
- Require an explicit checkbox and submit the exact state version and action fingerprint.
- Invalidate displayed messages, previews, and approval controls when the bearer token
  changes.
- Render untrusted message text through textContent; never interpolate it into HTML.
- Treat the approval response as a receipt only. No UI action sends a message or creates
  a provider intent, attempt, or delivery.

## Consequences

The candidate can complete synthetic import, inbox inspection, reply composition,
preview, and explicit approval in the existing browser sandbox. The approved preview can
be reloaded after browser restart, while stale or foreign state remains undiscoverable.
A browser integration regression verifies the end-to-end interaction, text-only rendering,
token-change invalidation, and zero provider delivery ledger rows.

The next integration step remains separate: execute an approved reply through the
SQLite sandbox provider and prove NO_EFFECT/restart recovery and exactly-once delivery.
No real inbox, production credential, network provider, or outbound message is used.


## Follow-up — explicit sandbox execution

ADR 0092 adds a separate execution panel after the approval receipt. The UI requires a second literal confirmation, reads the durable operation after browser reload, and exposes reconciliation only when the operation is ambiguous. This follow-up does not change the immutable, version-bound approval receipt or enable any network provider.
