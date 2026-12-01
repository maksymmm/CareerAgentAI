# ADR 0005: Enforce one sandbox delivery per message identity

- Status: Accepted
- Date: 2026-12-01
- Scope: SQLite sandbox communication provider

## Context

The sandbox delivery table already has a unique constraint on \`message_id\`, but a
second operation ID for an already delivered message was rejected only when the
provider attempted to insert the duplicate delivery. By then the provider outcome
plan had run and an attempt had been recorded inside the transaction. The database
rollback prevented a second durable effect, but the duplicate request still consumed
the plan and surfaced as a raw SQLite integrity failure rather than a deterministic
pre-delivery rejection.

## Decision

After handling a replay of the same operation ID, the provider checks for a delivery
with the same \`message_id\` under a different operation ID. The check executes inside
the existing \`BEGIN IMMEDIATE\` transaction, before the outcome plan and attempt
recording. If a delivery already exists, the provider raises
\`PreDeliveryCommunicationError\`; the losing operation's tentative intent is rolled
back and no provider attempt is consumed.

The original operation remains idempotently replayable. A confirmed no-effect retry
continues to use the original operation ID. The unique \`message_id\` constraint remains
in place as a final integrity guard.

## Consequences

- A delivered message cannot be delivered again under a different operation ID.
- Concurrent processes serialize the check with the provider effect through SQLite's
  writer transaction.
- The losing operation creates no durable intent, attempt, or delivery.
- The provider outcome plan is invoked only by the winning operation.
- The implementation remains local, deterministic, and network-free; it does not
  claim multi-host distributed locking.
