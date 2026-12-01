# ADR 0016: Verify complete sandbox withdrawal evidence identity

Status: Accepted as a production-readiness contract  
Date: 2026-12-01

## Context

The SQLite sandbox application-withdrawal provider persisted a fingerprint on both
the immutable withdrawal intent and the resulting effect. Its evidence verifier
previously compared only the application ID and provider submission ID. It could
therefore report `PRESENT` when the effect fingerprint had been altered, or report
`ABSENT_CONFIRMED` when an intent fingerprint was corrupt but no effect row existed.
It also returned the stored provider withdrawal ID without checking that it matched
the provider's deterministic application-scoped identity.

Candidate reconciliation treats provider evidence as authoritative. Incomplete
integrity checks at this boundary can therefore turn corrupted durable state into
a trusted recovery decision.

## Decision

Under the existing `BEGIN IMMEDIATE` writer lock, `verify_withdrawal` reads the
complete fingerprint and identity from the intent and effect rows.

- If an effect exists, its fingerprint, application ID, and provider submission ID
  must exactly match the immutable intent.
- The intent fingerprint is recomputed from the operation ID, application ID, and
  provider submission ID; malformed identities or a mismatch fail closed even when
  no effect row exists.
- A present effect must contain the deterministic provider withdrawal ID
  `sandbox-withdrawal:{application_id}`.
- Caller-supplied expected application and submission IDs are compared only after
  the durable identity has passed integrity validation.
- Any mismatch raises `PreApplicationWithdrawalError`; it is never converted to
  `PRESENT` or `ABSENT_CONFIRMED`.

The verifier remains read-only with respect to durable state and always rolls back
its inspection transaction.

## Consequences

- Corrupted effect fingerprints cannot be accepted as provider evidence.
- A corrupt intent cannot be interpreted as confirmed absence and then retried.
- A substituted provider withdrawal ID cannot be presented as the confirmed effect.
- Existing same-key idempotent replay, confirmed-no-effect retry, and owner-bound
  candidate reconciliation contracts remain unchanged.
- The implementation remains a local SQLite no-network sandbox; it does not contact
  employers or perform real application withdrawals.

## Regression evidence

Direct provider tests mutate the effect fingerprint, mutate an intent fingerprint
after a committed no-effect attempt, and substitute the provider withdrawal ID.
Each test verifies fail-closed behavior, unchanged effect counts, and a closed
SQLite transaction.
