# ADR 0085: Reopen a failed sandbox reply only with confirmed no-delivery evidence

- Status: Accepted
- Date: 2026-11-29
- Scope: CommunicationService and the SQLite sandbox mailbox

## Context

The communication service can prepare and execute a human-approved reply through the
durable external-action lifecycle. A provider-confirmed NO_EFFECT is classified as a
definite failure, but the service exposed a deliberate retry helper only for sends.
A reply therefore remained failed even when the sandbox provider could authoritatively
prove that no delivery had occurred. Reopening it without checking evidence would also
be unsafe because a stale or contradictory provider ledger must not be interpreted as
absence.

## Decision

Add CommunicationService.reopen_failed_reply(operation_id, parent_message_id,
message_id). It:

1. Loads the persisted parent and reply and requires the reply to remain a draft whose
   thread and in_reply_to identify that parent.
2. Requires the durable operation to be exactly communication.reply with the same
   message and parent identifiers.
3. Accepts only the FAILED state; ambiguous RECONCILIATION_REQUIRED operations must
   continue through the separate evidence-reconciliation contract.
4. Requires a configured provider evidence verifier and accepts reopening only when
   it returns ABSENT_CONFIRMED.
5. Transitions the same stable operation ID from FAILED to PREPARED. A subsequent
   reply call still requires a new literal human_approved=True decision.

A PRESENT, UNKNOWN, malformed, or unavailable provider observation cannot reopen the
reply. The SQLite sandbox provider additionally preserves the immutable parent
fingerprint introduced by ADR 0084 across the retry and restart.

## Consequences

A candidate-facing caller can recover a definite no-effect reply without creating a
new operation ID or risking duplicate delivery. The recovery is not automatic: the
caller must first record provider-confirmed absence and then obtain a fresh explicit
approval for the retry. All verification uses synthetic messages, temporary SQLite,
and the no-network sandbox provider.
