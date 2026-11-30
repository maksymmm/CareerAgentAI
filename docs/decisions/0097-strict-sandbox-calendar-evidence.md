# ADR 0097: Strict sandbox calendar evidence binding

## Status

Accepted for the no-network SQLite sandbox provider.

## Context

The calendar sandbox persists an immutable operation intent fingerprint and a separate
effect row containing the fingerprint, action name, and resulting event snapshot.
The previous evidence reader loaded only the snapshot. It could therefore report
PRESENT even if the effect row had lost its matching intent, its fingerprint had
been changed, or its action metadata no longer described the event's resulting status.
The previous snapshot decoder also accepted duplicate JSON members, unknown or missing
fields, nested structures, non-finite constants, and unbounded text.

Reconciliation evidence is a safety boundary: malformed or internally inconsistent
provider state must not be interpreted as a completed action or as confirmed absence.

## Decision

The SQLite sandbox calendar evidence reader now obtains the effect and intent in one
writer-reserved transaction. A present effect is accepted only when:

- both intent and effect fingerprints are lowercase SHA-256 digests and match exactly;
- the action is one of accept, decline, or reschedule;
- the resulting event status matches that action; and
- the event has a provider event identifier.

The event snapshot decoder accepts only the exact flat schema emitted by the provider.
It rejects duplicate JSON members (including escaped-equivalent names), unknown or
missing fields, nested values, non-finite constants, invalid field types, versions
outside SQLite's signed 64-bit positive range, invalid event models, and snapshots
larger than 32 KiB. These failures remain inconclusive evidence; the scheduling service
does not change the durable operation or event and does not retry the provider.

A missing effect remains ABSENT_CONFIRMED only when the evidence transaction
successfully observes no effect row. No provider outcome plan or write is invoked by
verification.

The CI workflow runs a second, independent 90% coverage CLI gate after pytest. The
gate still runs when pytest fails, unless the job is cancelled.

## Consequences

The sandbox can no longer turn malformed or rebound calendar evidence into a positive
reconciliation result. Existing canonical snapshots remain compatible. The stricter
decoder is intentionally limited to the SQLite sandbox provider; production provider
contracts must supply their own authoritative evidence validation.


## Negative-evidence history

ABSENT_CONFIRMED is now gated by the durable attempt ledger as well as the absence of an
effect row. If no intent and no attempts exist, the provider confirms that it never
started. If an intent exists, the ledger must be contiguous from attempt 1 and contain
only NO_EFFECT or INTERRUPTED_BEFORE_EFFECT outcomes. A missing effect row alongside
SUCCESS or TIMEOUT_AFTER_EFFECT, a missing intent/attempt, an attempt gap, or an unknown
outcome is inconclusive. The verifier never converts contradictory history into absence.
