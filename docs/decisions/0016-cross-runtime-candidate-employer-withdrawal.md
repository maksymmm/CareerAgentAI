# ADR 0016: Cross-runtime candidate employer-withdrawal single-winner acceptance

## Status

Accepted as a production-readiness regression contract for the sandbox workflow.

## Context

The candidate employer-withdrawal suite already submits duplicate approvals
concurrently through one RuntimeCandidateApp. That proves request concurrency
inside one composition, but it does not prove that two independent candidate
runtime compositions, each opening request-local SQLite connections, preserve
the same provider and tracker invariants.

A second browser tab or a separately hosted candidate runtime can submit the
same owner/application/state-version approval while the first sandbox provider
attempt is still active. The second runtime must not invoke its own provider
outcome plan or create another withdrawal effect.

## Decision

Add an authenticated loopback WSGI acceptance using two independent
RuntimeCandidateApp instances over one temporary file-backed SQLite database.

- Hold the first runtime inside its sandbox withdrawal outcome plan after the
  durable external-action claim has been made.
- Submit the same explicit owner/application/state-version approval through the
  second runtime while the first provider callback remains held.
- Permit the duplicate request to return the existing 409 approval_conflict
  while the operation is live, or the same candidate-safe 200 result if the
  durable terminal winner becomes visible first.
- Make the second runtime's provider outcome plan fail the test if invoked.
- After releasing the first provider callback, require at least one confirmed
  success and replay the terminal result through the second runtime using the
  exact next application state version.
- Inspect durable application, external-action, provider-attempt and provider
  effect state after both requests and the terminal replay.

The durable invariants are one provider attempt, one withdrawal effect, zero
provider replays, one succeeded application.withdraw operation, and one
WITHDRAWN application transition. The second runtime never invokes its
provider outcome plan.

## Scope and limitations

The acceptance uses two independent runtime compositions and separate loopback
WSGI listeners in one test process. It proves request-local storage and
cross-runtime idempotency for those compositions; it does not claim a separate
operating-system-process or power-loss test. SQLite provider evidence and the
existing durable operation contract remain the cross-process safety boundary.

Only synthetic application/submission data, temporary SQLite, authenticated
loopback HTTP and the no-network SQLiteSandboxApplicationWithdrawalProvider
are used. No production credential, employer contact, real application change,
outbound message, or calendar mutation is performed.
