# ADR 0056: Bound candidate decline recovery to event-scoped indexed rows

- Status: Accepted
- Date: 2026-11-30
- Scope: Candidate interview-decline pending and pointerless recovery

## Context

The pending-decline projection previously scanned up to 1,001 rows from the global
calendar.decline ambiguous-operation ledger, then parsed each payload to find one
candidate/event match. Unrelated candidates could consume the shared budget or expose
another candidate's malformed row as an availability failure. Replacing the scan with
only current/previous-version point lookups was insufficient: it hid a stale pointerless
operation after a later same-slot event version advanced.

## Decision

Create a partial expression index on the JSON event ID (guarded by json_valid), status
and operation ID for calendar.decline rows. Pending discovery scans at most 1,001
ambiguous rows for the requested event, failing closed above 1,000. It also checks the
event's validated active-action pointer and the deterministic current and immediately
preceding source-version operation IDs by primary key. Every matching ambiguous row
still undergoes strict JSON, owner, event, version and operation-ID validation. The
existing active-pointer and pointerless target checks remain authoritative.

## Consequences

- Unrelated ambiguous rows cannot consume another candidate's event-scoped scan budget.
- Malformed foreign JSON is excluded from the event index without raising JSON errors.
- Stale pointerless operations for the same event remain discoverable and fail closed.
- The scan is bounded and uses the event/status expression index without a temporary sort.
- Pending discovery remains provider-free and never retries a provider effect.
- Tests use synthetic SQLite operations and the no-network sandbox calendar provider.
