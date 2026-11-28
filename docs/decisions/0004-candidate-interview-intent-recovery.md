# ADR 0004: Owner-scoped candidate interview reconciliation intent recovery

## Status

Accepted as a production-readiness contract for the candidate sandbox.

## Context

The candidate dashboard can read a minimal run status and submit a version-bound
interview reconciliation observation. After a browser reload, status alone does not
identify which ambiguous calendar action is awaiting independent provider evidence.
The candidate must not guess the employer or local interview context, and the API
must not expose the durable operation identity or private workflow payload merely to
restore that context.

## Decision

Add authenticated, read-only
GET /v1/candidate/runs/{run_id}/interview-reconciliation.

- The projection checks the durable owner column before parsing the serialized run.
- It opens the existing database read-only and never initializes provider or workflow
  write schemas.
- It returns only the pending action kind/title, employer, local date/time, timezone,
  instruction, run ID and durable state version.
- Operation IDs, scheduling event IDs, provider IDs, candidate profile and private
  loop state are never projected.
- The browser accepts the intent only when its run ID and state version exactly match
  the status snapshot loaded immediately before it.
- Reconciliation remains a separate POST requiring the observed state version and
  independently verified provider evidence. The durable resolver rejects a concurrent
  version advance before recording the observation.

A non-pending run returns a minimal pending=false snapshot. Foreign and missing
runs remain indistinguishable. Malformed owned intents fail closed.

## Consequences

A candidate can recover the exact context needed to investigate an ambiguous calendar
response after browser reload without replaying the provider action. The projection is
read-only and has no calendar adapter. A state change between status and intent lookup
or between intent lookup and POST cannot authorize stale reconciliation.

Tests use synthetic data, temporary SQLite, loopback HTTP and Chromium only. No
production credential, real calendar, external provider or live mutation is used.
