# ADR 0081: Edited candidate message timeout-after-effect reconciliation

## Status

Accepted for the no-network candidate sandbox workflow.

## Context

The candidate draft editor persists subject/body changes and replaces the prompt-bound
approval fingerprint. The SQLite sandbox mailbox can then commit an outbound delivery
before the provider response is lost. After a runtime/browser restart, the candidate
must reconcile the exact edited message without sending it again or reusing an approval
captured before the edit.

## Decision

Keep the existing stable communication operation identity and route the ambiguous
outcome through the owner-scoped message-reconciliation workflow. The candidate must
reload status after restart and explicitly attest to the displayed run version before
recording the outcome. A positive reconciliation is accepted only when the sandbox
provider's durable delivery evidence exactly matches the edited message, including
its outbound direction and content.

The acceptance test first edits and explicitly approves the candidate message, then
forces TIMEOUT_AFTER_EFFECT. It closes the browser, WSGI listener and runtime, and
reopens the same temporary SQLite database with a provider plan that fails if invoked.
After restart it rejects both pre-edit and pre-send approvals. It deliberately corrupts
the provider-side body and proves reconciliation fails closed and clears the browser
attestation. After restoring the exact provider evidence, a fresh status read and new
attestation allow reconciliation to complete without another provider attempt.

## Consequences

- A durable provider delivery is not mistaken for a successful candidate workflow until
  exact evidence has been verified.
- Stale approvals cannot authorize a second send after restart.
- Mismatched provider content cannot complete the candidate run.
- Reconciliation does not invoke the provider outcome plan or increment delivery replay
  accounting.
- The candidate and provider ledgers converge on the exact edited outbound content.
- All effects are synthetic and local to SQLite; real outbound messaging remains out
  of scope.
