# ADR 0118: Owner-scoped candidate schedule action discovery

Status: accepted (candidate sandbox). Scope: read-only discovery of pending calendar actions.

## Decision

The candidate API exposes one event-scoped, authenticated read that discovers at most
one pending calendar operation after a browser or service restart. The lookup is backed
by a durable resource_id and a SHA-256 identity fingerprint over the operation ID,
action type, and complete canonical payload, plus an index over resource and operation
identity.
Existing calendar rows are backfilled during writable repository initialization;
malformed or conflicting legacy identities fail closed.

The projection accepts only a complete source snapshot bound to the exact event ID and
version. It recognizes either the unchanged source event or the exact version+1 target
already applied by the provider. A live active-action pointer must match the discovered
operation and source version; the persisted fingerprint detects operation-ID, source
snapshot, or target rewrites before pointerless recovery is surfaced. Multiple operations, missing pointers, malformed JSON,
missing nullable source fields, stale versions, and inconsistent event transitions
return a conflict instead of outcome none.

The endpoint returns only the action kind, lifecycle status, source/current versions,
event status, source/applied relation, and a reschedule target when relevant. It never
returns operation or provider IDs, raw payloads, errors, or candidate-private metadata. It opens
SQLite read-only and performs no provider calls, retries, or mutations.

## Consequences

- Candidate recovery can rediscover one prepared or ambiguous interview action after
  browser reload without relying on browser memory.
- Pointerless provider-applied actions can be surfaced only when the persisted event is
  the exact action target at source version + 1.
- The indexed resource lookup avoids scanning the full external-action ledger.
- A separate durable fingerprint binds pointerless recovery to the original operation
  identity and source event version.
- This is discovery only; candidate attestation and version-bound reconciliation remain
  a separate follow-up and are not implied by the GET response.
- All provider evidence remains in the no-network sandbox. No real calendar is read or
  modified.
