# ADR 0005: Revalidate communication reply parent before delivery

## Status

Accepted

## Context

A durable communication reply operation binds an operation ID to a reply message
and parent message ID. After a confirmed no-effect result or process restart, the
same prepared operation can be deliberately resumed. The persisted parent record
may no longer match the reply's immutable thread and `in_reply_to` fields because
of corruption, an incomplete migration, or an out-of-band write.

Checking the relationship only when the operation is first created is insufficient:
the retry path must not rely solely on a provider adapter to reject a stale parent.
A provider-neutral adapter may not independently enforce the relationship, and
claiming the draft before detecting the mismatch can strand a delivery claim.

## Decision

- Validate `reply.thread_id == parent.thread_id` and
  `reply.in_reply_to == parent.message_id` on every
  `CommunicationService.reply()` call, including retries of an existing operation.
- Repeat the relationship check in the external-action adapter before claiming the
  draft and before invoking the communication provider.
- Treat a missing or mismatched parent as a pre-delivery failure. Do not call the
  provider or create a delivery claim for that reply.

## Consequences

- A stale or corrupted parent binding cannot reuse a prepared reply operation.
- The adapter fails closed even when called outside the service's normal entry point.
- Existing operation IDs and payload schemas remain unchanged; no migration or HTTP
  contract change is required.
- The provider remains responsible for its own idempotency and evidence checks.
