# ADR 0128: Validate complete sandbox application submission evidence

- Status: Proposed
- Date: 2026-12-02
- Scope: No-network SQLite sandbox provider for application submissions

## Context

The sandbox provider previously treated the presence or absence of one ledger row as
authoritative evidence. It did not cross-check the retained intent fingerprint or
attempt history. A malformed database state could therefore be reported as PRESENT or
ABSENT, and a corrupted effect could be returned by an idempotent replay.

## Decision

1. Read the intent, attempt history, and optional effect as one provider evidence unit.
2. Require attempt numbers to be contiguous from one and every outcome to belong to the
   closed sandbox outcome vocabulary.
3. Treat ABSENT as authoritative only when there is no effect and every retained
   attempt is a no-effect/interrupted-before-effect outcome. An intent without attempts,
   an effect-producing attempt without an effect row, and orphan attempts/effects fail
   closed. A completely empty provider record remains authoritative absence.
4. Treat PRESENT as authoritative only when there is exactly one effect-producing
   attempt and it is the final attempt; all earlier attempts must be no-effect.
5. Recompute the intent fingerprint from the durable effect's job, application,
   artifact digest, and candidate snapshot digest. Require the intent and effect
   fingerprints to match, require canonical SHA-256 fields and the deterministic
   sandbox provider ID, and reject negative or malformed replay counters.
6. Apply the same validation before evidence reconciliation, observation, ledger
   enumeration, and idempotent replay. A rejected replay must not increment its counter.
7. Preserve the existing BEGIN IMMEDIATE writer lock for authoritative evidence reads
   and the atomic attempt/effect transaction.

## Security boundary

The SHA-256 fingerprint is an integrity checksum, not a keyed MAC. It detects
inconsistent or partially corrupted records, but it does not protect against an actor
who can rewrite every related SQLite row and recompute the fingerprint. The provider
remains a local, no-network test/sandbox adapter, not a production submission provider.

## Consequences

- Provider evidence fails closed on orphan, malformed, non-contiguous, or contradictory
  durable records.
- A valid no-effect attempt can still be retried under the same idempotency key.
- A valid effect remains replayable without creating another provider-side effect.
- No schema migration is required; the change validates the existing intent, attempt,
  and ledger tables.