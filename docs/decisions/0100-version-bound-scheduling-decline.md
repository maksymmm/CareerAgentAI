# ADR 0100: Bind candidate-approved versions at the scheduling decline boundary

- Status: Accepted
- Scope: SchedulingService decline operations invoked after candidate review or approval

## Context

A candidate-facing route can read and validate an event version, then call
SchedulingService.decline. The service rereads the event before preparing its
durable external-action intent. A concurrent scheduling writer can advance the event
between those reads. Without carrying the candidate-approved version into the service,
the decline can be prepared against a newer slot that the candidate did not approve.

## Decision

- Add an optional expected_version argument to SchedulingService.decline.
- Validate it as a positive SQLite signed-64-bit integer before any durable intent is
  created.
- For a new operation, require the current event version to equal the supplied version
  before preparing the provider intent.
- For an existing operation, require its immutable source event_version to equal the
  supplied version. This preserves idempotent replay of the same approved operation
  after its successful event transition without allowing the same operation ID to be
  rebound to another approval version.
- Keep the argument optional for existing trusted callers; candidate-facing routes
  must pass the version from the candidate-approved snapshot.

## Consequences

- A concurrent event-version advance fails before intent creation and before provider
  invocation.
- A replay remains tied to the exact original candidate approval.
- The adapter's existing compare-and-swap remains the final guard if the event changes
  after the service read.
- Regression tests cover the route-to-service race, invalid versions, successful
  replay, and rejection of a different version.
- Tests use temporary SQLite and the fake calendar adapter only; no real calendar or
  production credential is used.
