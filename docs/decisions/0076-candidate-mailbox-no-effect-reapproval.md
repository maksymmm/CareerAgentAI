# ADR 0076: Require fresh candidate approval after a no-effect mailbox attempt

## Status

Accepted.

## Context

The candidate career loop already distinguished a confirmed no-effect mailbox send
from an ambiguous delivery. The sandbox provider records the attempt and returns a
pre-delivery failure, leaving the durable external-action operation in `failed`.
However, the loop retained the previous `approved_human_action` and remained in
`message_send`. A later `continue_run()` after restart could therefore reopen the
failed operation and send again without asking the candidate to review and approve
the message again. The same stale snapshot can remain if the provider's no-effect
attempt commits but the candidate-loop write that should restore the approval prompt
fails.

A no-effect result proves that the previous provider attempt did not deliver the
message. It does not prove that the candidate still authorizes a later send, nor
should a status/prompt read or recovery call act as that authorization.

## Decision

When a message send returns no confirmed delivery and the durable external-action
operation is `failed`, clear the previous approved action and return the run to
`message_approval`. Recreate a prompt for the exact persisted draft, explicitly
stating that the previous attempt had no effect and another attempt requires fresh
candidate approval.

Keep the stable operation ID and canonical message intent. Only the prompt-bound
approval endpoint may move the run back to `message_send`; that explicit decision
reopens the failed operation and lets the SQLite sandbox provider record the next
attempt. In addition, `continue_run()` detects a stale `message_send` snapshot whose
exact operation is durably failed. Under the per-run execution lease it rechecks the
operation/action/message binding, validates that the original draft remains present,
clears the stale approval, and persists the fresh approval prompt. A restart,
`continue_run()`, status read, or approval-prompt read must not invoke the provider.

## Consequences

The candidate can review the same durable draft before retrying. The provider keeps
one idempotency intent with contiguous attempt history; a no-effect attempt followed
by one approved success produces one delivery and zero replays. If the candidate
does not reapprove, the workflow remains paused at the human-action boundary. A
SQLite trigger regression forces the candidate-loop approval-snapshot write to fail
after the provider attempt; after restart, `continue_run()` repairs the stale state
without another provider attempt.

The acceptance uses synthetic candidate/message data, temporary SQLite, authenticated
loopback WSGI, Chromium, and the no-network SQLite sandbox mailbox. It does not send
real messages or use production credentials. This is a same-process runtime/browser
restart test, not a separate-process or power-loss durability claim.
