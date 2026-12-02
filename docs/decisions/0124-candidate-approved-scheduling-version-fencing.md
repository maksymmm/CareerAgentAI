# ADR 0124: Candidate-approved scheduling version fencing

## Status

Accepted

## Context

The candidate schedule projection includes a durable event state version. A candidate
may review version N while another writer advances the event to version N+1 before
the candidate's accept, decline, or reschedule request reaches the scheduling service.
Without an explicit expected version, the service can read the newer event and prepare
an operation for a slot the candidate did not approve.

The SQLite action claim already compares the prepared source version atomically, but
that check alone does not reject a candidate request whose view was stale before the
service began. It also must not break idempotent replay after a successful operation
has advanced the event.

## Decision

Add an optional `expected_version` argument to `SchedulingService.accept`,
`decline`, and `reschedule`.

When supplied:

- It must be a positive plain integer (booleans and coercible numeric/string values
  are rejected).
- A new operation is rejected with `SchedulingOperationConflict` before durable
  intent preparation when the current event version differs.
- An existing operation is replayable only when its durable `event_version` equals
  the candidate-approved version. The current event may have advanced since that
  operation succeeded; replay returns the original durable outcome and does not
  execute the provider again.
- If the event changes after the initial read, the existing SQLite
  `claim_action(expected_version=...)` transaction remains the final atomic fence
  before provider execution.

The argument remains optional for compatibility with existing internal callers.
Candidate-facing endpoints must always pass the exact `state_version` shown in the
owned event snapshot and must derive operation identity on the server.

## Verification

Regression tests cover:

- stale candidate versions for accept, decline, and reschedule, with no intent or
  provider attempt;
- malformed expected versions, including booleans, zero, negative, float, and text;
- replay bound to the original source version after a later event transition;
- rejection when an existing operation is presented with a different approved
  version; and
- a concurrent event-version advance after the service read but before SQLite claim,
  proving the provider is not called.

All tests use the fake calendar adapter and temporary SQLite. No production
credentials or live calendar provider are used.

## Consequences

The service can distinguish a candidate's approved snapshot from a newer current
event without changing legacy internal callers. The candidate HTTP action endpoints
remain a separate follow-up; this ADR does not claim that those endpoints are
implemented.
