# ADR 0133: Canonical UTC reschedule target evidence

- Status: Accepted
- Date: 2026-12-02

## Context

Candidate reschedule requests carry an explicit numeric UTC offset and an IANA
timezone. The HTTP boundary validates that the submitted wall time and offset
agree with that timezone, then normalizes the instant to UTC before persisting
the approved operation. SQLite event snapshots and sandbox provider effects
therefore use canonical UTC timestamps while retaining the IANA timezone as a
separate display/intent field.

Python datetime equality compares aware values by instant. If a durable provider
event or prepared operation is corrupted from a canonical UTC timestamp to an
alternate offset representing the same instant, normalization can erase the
corruption before the reconciliation boundary compares the target. A different
event identity, target instant, or IANA timezone can also contradict the
candidate-approved reschedule intent after restart.

## Decision

- Share one validator for incoming explicit-offset timestamps and require the
  wall time and offset to agree with the canonical IANA timezone.
- Require timestamps read from durable candidate action projections, prepared
  reschedule intents, and sandbox provider event JSON to use the canonical UTC
  offset before any normalization.
- Parse and validate the complete prepared reschedule interval through one
  helper before provider execution, replay, or reconciliation.
- Compare provider evidence against the prepared event identity, action status,
  UTC target interval, and exact IANA timezone.
- On malformed or contradictory evidence, return the existing sanitized
  candidate conflict without changing the source event, action claim, provider
  attempt history, effect count, or replay count.

## Consequences

The sandbox continues to store instants in UTC and timezone names separately.
Candidate-entered local timestamps remain accepted only when their explicit
offset matches the selected IANA zone. Legacy or corrupted durable timestamps
using a non-canonical offset fail closed rather than being silently normalized.
No real calendar provider or network integration is introduced.
