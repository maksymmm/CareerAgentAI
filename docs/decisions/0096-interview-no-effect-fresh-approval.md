# ADR 0096: Require fresh approval after confirmed no-effect interview reconciliation

- Status: Accepted
- Date: 2026-11-29
- Scope: Candidate autonomous-loop interview acceptance recovery

## Context

An ambiguous calendar acceptance pauses the candidate loop in
`INTERVIEW_RECONCILIATION`. The candidate may later submit a version-bound
observation that the provider confirms no calendar effect occurred.

Previously, the resolver marked the durable operation retryable, restored the
`INTERVIEW_ACCEPT` phase, and immediately continued the loop. That reused the
original approval without presenting a new decision after reconciliation. The
candidate-facing action was labelled as confirmation of no calendar action, while
the backend could invoke the calendar provider again in the same request.

The reconciliation operation also trusted the operation and event identifiers
stored in the pending action without re-deriving the run's expected operation key
or checking the persisted approved interview action.

## Decision

- Before provider reconciliation, require the pending operation ID to equal the
  deterministic `:interview-accept` child ID for the run.
- Require the pending event ID, persisted approved action event ID, and
  durable `calendar.accept` operation payload event ID to equal the run's requested
  schedule event. A fresh provider observation requires
  `RECONCILIATION_REQUIRED`; crash recovery permits only `SUCCEEDED` for a
  completed observation or `PREPARED` for a previously confirmed absence.
- Keep provider evidence verification in `SchedulingService`; inconclusive or
  mismatched evidence remains a conflict and cannot change loop state.
- When evidence confirms completion, continue the existing idempotent success path.
- Permit replay of a durable `SUCCEEDED` operation for a completed observation or
  `PREPARED` operation for an absent observation when the loop snapshot write failed
  after the operation commit; reject every other status combination.
- When evidence confirms absence, persist a new `APPROVE_INTERVIEW` human gate
  containing the exact previously approved event details, clear the old approval,
  and return without calling the provider again.
- The browser accepts the resulting `interview_approval` phase and directs the candidate to reload the fresh prompt.
- Reuse the same durable operation ID only after the candidate submits a fresh,
  version- and fingerprint-bound approval. A fresh decline terminates the run without
  a provider retry.

## Consequences

- A no-effect observation is no longer interpreted as permission to repeat a
  consequential calendar action.
- The candidate can inspect and approve the exact event again after a restart.
- The same operation identity is preserved, retaining provider idempotency and
  durable recovery history.
- Rebound operation/event IDs and payload event IDs fail before provider evidence lookup.
- Regression tests cover restart, fresh approval, decline, operation/event/payload
  identity tampering, and the crash window between durable operation reconciliation
  and loop snapshot persistence, using only synthetic data and local fake providers.
