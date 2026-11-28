# ADR 0069: Candidate application timeout-after-effect recovery across runtime restart

- Status: Accepted
- Date: 2026-11-28

## Context

The durable SQLite submission provider can commit one application effect and then
return TIMEOUT_AFTER_EFFECT. Provider-level tests already cover its ledger and
evidence contract, but they do not prove that the candidate approval gate, owner-scoped
browser state, runtime restart, provider evidence, and application tracker compose
without a duplicate submission or an unsupported terminal transition.

## Decision

Add a Chromium acceptance using two RuntimeCandidateApp instances over one durable
SQLite database.

- Start a synthetic candidate run and explicitly approve the exact prepared application
  artifact through the candidate dashboard.
- Configure the first runtime's sandbox submission outcome plan to return
  TIMEOUT_AFTER_EFFECT after the SQLite provider commits the submission ledger row.
- Require the run to enter application reconciliation with one attempt, one provider
  ledger effect, zero replays, and a reconciliation-required external-action operation.
- Close the first runtime and verify PRESENT evidence through a separate
  SQLiteSandboxSubmissionProvider instance whose outcome plan must not be invoked.
- Open a second runtime with a plan that fails if invoked; reload Chromium and require
  the owner-authenticated, version-bound application reconciliation state to return.
- Submit a provider submission ID belonging to a different application and require
  reconciliation to fail closed without changing the operation, application tracker,
  provider attempts, or provider ledger.
- Require a fresh status read and explicit candidate attestation before submitting the
  exact provider ID returned by independent evidence lookup.
- Require the candidate run and tracked application to become complete/applied without
  another provider attempt or replay.

## Consequences

The application submission path now has a candidate-facing browser/runtime acceptance
for the timeout-after-effect crash window. The test proves one provider attempt, one
durable submission effect, zero replays, rejection of foreign provider identity,
independent evidence lookup, and restart-safe completion of the application workflow.

This is evidence for the local SQLite sandbox provider only. It does not claim
power-loss durability or exactly-once behavior from a real applicant-tracking system.

All data is synthetic; the runtime uses the local no-network SQLite provider and
loopback HTTP. No production credentials, real applications, external ATS, recruiter
messages, or live calendar actions are used.
