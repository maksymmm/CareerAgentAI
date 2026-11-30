# ADR 0005: Candidate HTTP reconciliation fails closed on UNKNOWN evidence

- Status: Accepted
- Date: 2026-11-30
- Scope: Candidate message-reconciliation HTTP workflow

## Context

The sandbox communication provider can return UNKNOWN when it cannot establish a
trustworthy delivery outcome. A candidate may still submit either delivered=true or
delivered=false through the authenticated, state-version-bound reconciliation route.
Neither claim is safe to persist while provider evidence remains inconclusive.

## Decision

The candidate workflow treats inconclusive communication evidence as a conflict.
The loop must retain MESSAGE_RECONCILIATION, the pending human action and its state
version; release its temporary execution lease; and avoid changing the communication
message direction, external-action status, provider attempt count or durable delivery
ledger. The HTTP boundary returns only the existing sanitized
409 {"error":"approval_conflict"} response for either candidate claim.

After a fresh owner-scoped status read, the candidate may retry the same version-bound
action only when the provider can return authoritative evidence. A verified delivery
may then complete the workflow without invoking the provider send operation again.

## Verification

A production-composition WSGI regression uses a temporary SQLite database and a
no-network SQLiteSandboxCommunicationProvider subclass. It creates one synthetic
timeout-after-effect delivery, forces UNKNOWN evidence for both candidate outcomes,
checks exact durable state before and after each HTTP conflict, then enables authoritative
PRESENT evidence and resolves the same pending action. The final ledger must contain
one attempt, one delivery and zero replays.

This ADR does not claim network-provider consistency or distributed locking.
