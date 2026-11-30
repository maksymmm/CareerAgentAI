# ADR 0098: Candidate reschedule reconciliation

## Status

Accepted — sandbox-only implementation.

## Context

The candidate schedule-action inbox can restore active calendar operations after a
browser/runtime restart, but discovery alone leaves a candidate unable to close an
ambiguous reschedule whose provider effect may already exist. A client assertion is
not sufficient evidence, and a reconciliation endpoint must not become a retry path.

## Decision

Add an authenticated, owner-scoped
`POST /v1/candidate/schedule-actions/reconcile` operation for positive reschedule
reconciliation only. The request binds the event ID, source state version, action kind,
and an opaque SHA-256 fingerprint over the private operation ID, action type, and
complete durable payload. The server rechecks the candidate owner, active-action
pointer, operation status, exact prepared source snapshot, and fingerprint.

The service then asks the configured no-network SQLite calendar provider for durable
evidence. Only a PRESENT event matching the immutable source identity and the exact
reschedule target can complete the local event transition. ABSENT or inconclusive
evidence is rejected without changing the event or operation. The candidate cannot
submit a provider event ID, choose an operation ID, declare a negative outcome, or
request provider execution.

The UI requires a separate explicit checkbox, validates the returned event version,
status, and target slot, and reloads the recovery inbox after success. A stale token,
source version, fingerprint, action pointer, or provider observation fails closed.

## Consequences

- Candidate recovery can close a provider-confirmed reschedule after restart.
- Reconciliation does not execute or replay a calendar action.
- Operation/provider/application/owner identifiers remain private.
- Negative reconciliation and fresh-approval retry are intentionally deferred.
- The endpoint is sandbox-only; no production calendar credentials or network
  provider are configured.
