# ADR 0056: Bound candidate decline recovery to deterministic operation keys

- Status: Accepted
- Date: 2026-11-30
- Scope: Candidate interview-decline pending and pointerless recovery

## Context

The pending-decline projection previously scanned up to 1,001 rows from the global
calendar.decline ambiguous-operation ledger, then parsed each payload to find one
candidate/event match. The row cap bounded one query, but unrelated candidates could
consume the entire budget. A malformed foreign payload could also make an otherwise
valid candidate recovery unavailable. The same global scan was repeated for the
read-only snapshot and the writable recovery pass.

## Decision

Resolve only deterministic operation keys for the requested owner-scoped event:

- the event's validated active_action_operation_id, when present;
- the operation ID derived from the authenticated candidate, event and current event
  version; and
- the operation ID derived from the same candidate/event and immediately preceding
  source version, when the event version is greater than one.

Each candidate key is read by the external_action_operations.operation_id primary
key. The lookup is therefore bounded to at most three point queries per projection
pass. Every matching ambiguous row still has its JSON payload, action type, owner,
event, source version and deterministic operation identity validated. The existing
active-pointer and pointerless target checks remain authoritative.

## Consequences

- Unrelated ambiguous rows cannot consume a shared 1,000-row budget.
- Malformed foreign-candidate payloads cannot block another candidate's recovery.
- Active-pointer and pointerless recovery retain their exact identity/version fences.
- Pending discovery remains provider-free and never retries a provider effect.
- Tests use synthetic SQLite operations and the no-network sandbox calendar provider.
