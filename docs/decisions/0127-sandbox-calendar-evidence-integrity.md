# ADR 0127: Sandbox calendar evidence integrity

## Status

Accepted for the no-network SQLite sandbox provider.

## Context

The sandbox calendar provider persisted an operation intent fingerprint and an effect
fingerprint, action name, and serialized event. Its evidence lookup previously read only
the serialized event by operation ID. It did not prove that the effect fingerprint still
matched the intent, that the event payload had remained unchanged since the provider
commit, or that the attempt history was consistent with the reported effect. Replay
also returned the stored event without validating those relationships.

Candidate reconciliation treats PRESENT and ABSENT_CONFIRMED as authoritative
observations. A malformed or internally inconsistent sandbox ledger must therefore
fail closed rather than become a positive or negative provider claim.

## Decision

- Persist a domain-separated SHA-256 digest of the exact canonical event JSON alongside
  each sandbox calendar effect.
- Validate the effect fingerprint against the operation intent fingerprint before
  returning or reporting an effect.
- Require the recorded action to be one of accept, decline, or reschedule and require
  the event status to match that action.
- Decode only the exact event field set, reject duplicate JSON members and non-finite
  constants, and require the serialized payload to equal the canonical re-encoding.
- Validate attempt numbers as contiguous from one, reject unknown outcomes, and require
  exactly one terminal effect-producing attempt at the end of the history when an effect
  exists. A confirmed absence may contain only no-effect/interrupted-before-effect
  attempts.
- Reject orphan effect or attempt rows and reject an intent with no durable attempt.
- Validate the same evidence before idempotent replay.
- Use a deferred SQLite read transaction for evidence lookup so intent, effect, and
  attempt rows are observed from one snapshot without taking a write reservation.
- Migrate the existing effect table by adding an event digest. Backfill only rows whose
  event payload decodes to the exact canonical event schema. Malformed legacy rows keep
  a null digest and remain unverifiable.

## Consequences and limits

- Provider reconciliation cannot claim PRESENT or ABSENT_CONFIRMED from an internally
  inconsistent attempt/effect ledger.
- A modified event payload is rejected unless its stored digest also changes; a
  duplicate-key or non-canonical payload is rejected even if a matching digest is
  supplied.
- A legacy canonical row is sealed to its current stored payload during migration.
  The migration cannot identify a valid-looking payload that was modified before the
  digest column existed.
- SHA-256 here is an integrity checksum, not a keyed MAC. An actor able to rewrite the
  SQLite database and both payload and digest can forge a self-consistent record. The
  sandbox remains a local test provider, not a trust anchor for a hostile database
  administrator or a production calendar.
- No network provider, production credential, real calendar, application, or outbound
  message is introduced.
