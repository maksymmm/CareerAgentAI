# ADR 0120: Candidate dashboard discovery of pending calendar actions

Status: accepted for the candidate sandbox. Depends on ADR 0118 and ADR 0119.

## Context

The authenticated read-only `GET /v1/candidate/schedule-action?event_id=...`
projection can rediscover a durable accept, decline, or reschedule action after a
browser/runtime restart. Until the candidate dashboard consumes it, candidates must
leave the dashboard and issue the endpoint manually to determine whether an event
has an unresolved calendar action.

The discovery response is not provider evidence, candidate attestation, or
authorization to retry. It is also tied to one exact event version; a selected event
can change while the request is in flight.

## Decision

Add an explicit pending-calendar-action panel to the candidate sandbox event detail.

- Require the candidate to load an authenticated owned event before enabling discovery.
- Call only the existing read-only per-event schedule-action endpoint.
- Validate the exact response shape, action/status enums, source/current version
  relationship, event status, and reschedule target before rendering.
- Compare the returned current version and status with the event snapshot currently
  selected in the dashboard; reject stale or mismatched projections.
- Render an allowlisted summary only. Never render operation IDs, provider IDs,
  raw payloads, or internal errors.
- Clear discovery state on event changes, browser reload, and bearer-token changes.
- Keep the panel read-only: it does not attest evidence, reconcile, retry, or execute
  a calendar provider action. Existing version-bound server routes remain the only
  write boundary.

## Consequences

Candidates can rediscover an uncertain accept, decline, or reschedule from the
existing event list after a browser restart. A stale response cannot be attached to a
different event selection, and malformed/private fields fail closed. Browser
acceptance uses synthetic events and the no-network SQLite sandbox provider; no real
calendar is modified.
