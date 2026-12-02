# ADR 0132: Candidate calendar reconciliation rejects malformed attempt history

- Status: Proposed
- Date: 2026-12-02
- Scope: Candidate-facing reconciliation over the SQLite sandbox calendar provider

## Context

The candidate calendar workflow treats provider evidence as authoritative only when the
sandbox ledger is internally consistent. Existing HTTP regressions prove that a stored
effect with a corrupted event identity is rejected across accept, decline, and reschedule.
The provider also validates contiguous attempt numbering and requires exactly one
effect-producing terminal attempt when an effect exists. That invariant must remain
effective at the candidate HTTP boundary after a process restart, not only in a direct
provider unit test.

A candidate's positive or negative attestation is not a substitute for provider evidence.
If attempt history has a gap or claims NO_EFFECT while an effect row exists, neither
PRESENT nor ABSENT_CONFIRMED is authoritative.

## Decision

1. Exercise the real authenticated candidate decision and reconciliation routes using
   a spawned process for the provider action and a fresh runtime for reconciliation.
2. Corrupt attempt history in two independent ways: make attempt numbers non-contiguous,
   and replace the terminal TIMEOUT_AFTER_EFFECT outcome with NO_EFFECT while retaining
   the committed effect.
3. Require both completed=true and completed=false claims to return sanitized HTTP
   409 for accept, decline, and reschedule.
4. Prove rejected claims preserve the candidate event snapshot, active-action pointer,
   reconciliation-required external operation, corrupted attempt row, single provider
   effect, and zero replay count.
5. Inject a provider callback that fails if invoked during reconciliation, proving this
   evidence-only path does not replay or execute the provider.

## Consequences and limits

- Malformed attempt history cannot be converted into a candidate-approved positive or
  negative outcome at the HTTP boundary.
- The regression covers a spawned provider process followed by a fresh candidate
  runtime, temporary file-backed SQLite, and the no-network sandbox provider.
- The test proves application-level restart behavior, not filesystem or power-loss
  durability beyond SQLite's configured guarantees.
- The checksum remains an integrity checksum rather than a keyed MAC; it does not
  defend against an actor who can rewrite the complete database consistently.

## Verification

Require the full Python 3.12 GitHub Actions workflow on the exact PR head, including
pytest-cov >=90% and the independent two-decimal coverage CLI gate. The regression must
cover accept, decline, and reschedule with both malformed-history variants and both
candidate reconciliation claims.
