# ADR 0018: Recover candidate employer withdrawal after terminal ledger write failure

- Status: Proposed
- Date: 2026-11-30

## Context

The candidate-approved employer-withdrawal workflow persists a durable external-action
intent before calling the SQLite sandbox provider. The provider can commit its immutable
withdrawal effect before the application process durably records the operation's
terminal status.

A failure of both the `IN_PROGRESS → SUCCEEDED` write and the conservative
`IN_PROGRESS → RECONCILIATION_REQUIRED` fallback leaves the durable operation
`IN_PROGRESS`, while the provider effect exists and the candidate application claim
remains held. A process restart must not interpret that state as permission to call the
provider again.

## Decision

Prove the full failure window across independent operating-system processes:

1. Process A starts an authenticated, version-bound candidate withdrawal.
2. A deterministic SQLite trigger allows the provider's own transaction and the
   `PREPARED → IN_PROGRESS` claim, but aborts both terminal external-action status
   writes for that operation.
3. The sandbox provider commits one withdrawal effect; the HTTP request returns a
   sanitized 500 and the durable action remains `IN_PROGRESS`.
4. Process A is stopped. The test verifies the application remains at its source
   version with the same durable withdrawal claim.
5. The test removes the injected trigger and ages only the operation timestamp beyond
   the existing five-minute live-call grace.
6. Process B starts with a provider plan that fails if invoked. The same candidate
   approval must classify the stale operation as ambiguous, verify exact `PRESENT`
   evidence, persist `SUCCEEDED`, and complete the application transition.
7. A terminal replay through Process B must remain read-only.

The final durable assertions require one provider attempt, one effect, zero replays,
one succeeded operation, one version+1 withdrawn application, and a cleared claim.

## Consequences

- A provider effect is not lost when both terminal ledger writes fail.
- Restart recovery is evidence-driven and does not re-execute the provider.
- The application remains claimed until the provider effect is reconciled and the
  local versioned transition completes.
- The test demonstrates process-restart recovery for the injected SQLite failure
  window; it is not a power-loss, filesystem, host, or production-employer durability
  claim.
- The test uses only synthetic data, loopback HTTP, temporary SQLite, and the
  no-network sandbox withdrawal provider. No production credentials, real employer
  contact, applications, outbound messages, or calendar mutations are used.
