# 0090 — Evidence-verified sandbox reply no-effect recovery

Status: accepted

## Context

The communication application service can safely reopen a failed send after a definite
no-effect result, but the same retry boundary does not support `communication.reply`.
A candidate reply can therefore remain permanently failed after a sandbox provider
confirms that no delivery occurred. Retrying with a new operation ID would weaken
idempotency, while reopening without checking the persisted parent or provider evidence
could duplicate a delivery that actually committed.

## Decision

Generalize failed communication recovery to sends and replies:

- Require the persisted message to remain a draft and the durable operation to bind its
  exact message ID.
- For replies, require the exact persisted parent ID, thread, `in_reply_to`, and reverse
  sender/recipient binding before reopening.
- Reject extra or substituted operation payload fields.
- When the service requires provider evidence, require authoritative
  `ABSENT_CONFIRMED` evidence before reopening a failed operation.
- Keep the stable operation ID; the caller must supply a fresh explicit human approval
  to execute the reopened operation.
- Preserve the existing `reopen_failed_send` method as a compatibility alias.
- Keep ambiguous outcomes in reconciliation; PRESENT evidence must never be converted
  into a retryable failure.

## Consequences

A definite sandbox reply `NO_EFFECT` can be safely reopened after process restart and
retried under the same idempotency key only after fresh approval. A timeout after a
committed effect remains reconciliation-required; provider evidence resolves it without
calling the provider again. Regressions cover restart, one delivery, zero replay,
present-evidence rejection, and parent/address rebinding.

The tests use temporary SQLite, synthetic `.example.test` messages, and the no-network
SQLite sandbox provider. No real inbox, outbound message, production credential, or
calendar action is used.
