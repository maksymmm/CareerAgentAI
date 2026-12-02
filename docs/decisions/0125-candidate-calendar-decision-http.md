# ADR 0125: Candidate-approved calendar decision HTTP boundary

## Status

Accepted for the sandbox candidate API.

## Context

The candidate schedule collection and event detail are owner-scoped read-only projections. The scheduling service already persists an external-action intent before provider execution, requires explicit human approval, and claims the event with an atomic SQLite compare-and-swap. The candidate API still needs a narrow HTTP boundary that binds a decision to the exact event version the candidate reviewed.

## Decision

Add authenticated `POST /v1/candidate/schedule-event/decision` for `accept`, `decline`, and `reschedule`.

- Require `confirm: true` and the positive signed-64-bit `state_version` from the owned event snapshot.
- Reject unknown fields, duplicate JSON members, caller-supplied operation/provider identities, and incomplete or invalid reschedule targets.
- Derive a stable operation ID on the server from the authenticated candidate, event, source version, action, and normalized target slot.
- Check the candidate-approved version before intent preparation; retain the repository's `claim_action(expected_version=...)` as the final race fence.
- Execute only through `SQLiteSandboxCalendarProvider` in the candidate sandbox.
- Return a minimal success result, a 202 reconciliation-required result for ambiguous provider outcomes, or a sanitized conflict/failure response. Never blindly replay an ambiguous action.

The service's expected-version argument remains optional for existing internal callers; the candidate HTTP route always supplies it.

## Consequences

The API can safely accept candidate decisions without exposing provider IDs or operation IDs. A definite no-effect provider failure can retry the same derived operation key; an ambiguous outcome cannot execute again through a repeated POST. Candidate dashboard controls and a dedicated pending-action reconciliation panel remain follow-up work. No real calendar provider or production credential is introduced.
