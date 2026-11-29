# Decision 0086: Replies require a delivered parent message

## Context

A reply carries a thread ID and an `in_reply_to` identifier, but those identifiers alone
do not prove that the parent represents a message that was actually sent or received.
The communication repository can also contain unsent drafts. Allowing a reply to target
a draft would create a conversation edge to a message that has never existed outside the
candidate's local preparation state.

## Decision

- `CommunicationService.reply()` rejects a persisted parent whose direction is `draft`.
- The rejection occurs before the reply draft is saved and before an external-action
  operation is prepared.
- The deterministic fake provider independently rejects direct reply calls whose parent
  direction is `draft`, using the pre-delivery error contract.
- Inbound and outbound parents remain valid; this decision excludes only unsent drafts.
- No provider attempt, delivery, or replay may be created for a rejected parent.

## Verification

Regression tests cover both the service boundary and direct fake-provider invocation.
They assert zero provider calls, no prepared external-action operation, and no persisted
reply draft for the service rejection.

All test data is synthetic and all providers are no-network. No live communication
system or production credential is involved.
