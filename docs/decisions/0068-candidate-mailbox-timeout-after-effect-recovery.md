# ADR 0068: Candidate mailbox timeout-after-effect recovery across runtime restart

- Status: Accepted
- Date: 2026-11-28

## Context

The candidate runtime can inject a deterministic outcome plan into its SQLite sandbox
mailbox. The provider may commit one outbound delivery and then raise a timeout, leaving
the external-action operation ambiguous. A provider-only test does not prove that the
candidate approval workflow, runtime restart, owner-authenticated browser state, and
version-bound reconciliation compose correctly without replaying the delivery.

## Decision

Add a Chromium acceptance using two RuntimeCandidateApp instances over one durable
SQLite database.

- Start a synthetic candidate run and explicitly approve its application and exact
  recruiter-message draft through the candidate dashboard.
- Configure the first runtime's communication outcome plan to return
  TIMEOUT_AFTER_EFFECT after the SQLite mailbox commits the delivery.
- Require the run to enter message reconciliation with one attempt, one outbound
  delivery, zero replays, and a reconciliation-required external-action operation.
- Close the first runtime and verify PRESENT delivery evidence through a separate
  SQLiteSandboxCommunicationProvider instance.
- Open a second runtime with a plan that fails if invoked; reload Chromium and require
  the owner-authenticated workflow to restore message reconciliation.
- Require the candidate to explicitly attest the observed outcome and reconcile the
  exact durable state version.
- Require the run to complete without invoking the second runtime's send plan.

## Consequences

The candidate mailbox now has an end-to-end browser/runtime acceptance for the
timeout-after-effect crash window. The test proves one provider attempt, one durable
delivery, zero replays, independent evidence lookup, and restart-safe completion.

This is evidence for the local SQLite sandbox provider only. It does not claim
power-loss durability or exactly-once behavior from a real mailbox provider.

All data is synthetic; the runtime keeps network providers and consequential actions
disabled. No production credentials, real applications, recruiter messages, or live
calendar actions are used.
