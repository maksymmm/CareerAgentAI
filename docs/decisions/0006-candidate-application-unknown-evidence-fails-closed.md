# ADR 0006: Candidate application reconciliation fails closed on UNKNOWN evidence

- Status: Accepted
- Date: 2026-11-30
- Scope: Candidate application-submission reconciliation HTTP workflow

## Context

The sandbox submission provider can return UNKNOWN when it cannot establish a
trustworthy application-submission outcome. A candidate may submit either
submitted=true or submitted=false through the authenticated, state-version-bound
reconciliation route. Neither claim is safe to persist while provider evidence is
inconclusive.

## Decision

The candidate workflow returns the existing sanitized 409 approval_conflict response
for either claim. It retains the application reconciliation gate, durable state version,
prepared application intent, submission claim, provider operation, attempt and ledger.
The temporary execution lease must be released after each rejected claim. No second
provider attempt or new application effect is permitted.

After a fresh owner-scoped status read, the same pending action may be resolved only
when provider evidence becomes authoritative. A verified submission completes the
application tracker without creating a second provider-side effect; an idempotent
replay may be used to validate the already durable result.

## Verification

A production-composition WSGI regression uses synthetic candidate/job/application IDs,
temporary SQLite and a no-network SQLite sandbox provider subclass. It creates one
timeout-after-effect submission, forces UNKNOWN evidence for both candidate claims,
checks durable state and the application claim after each HTTP conflict, then enables
authoritative PRESENT evidence and resolves the same pending action. The final ledger
must contain one effect and one recorded attempt.

This ADR does not claim network-provider consistency or multi-host distributed locking.
