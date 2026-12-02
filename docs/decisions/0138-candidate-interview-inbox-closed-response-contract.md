# ADR 0138: Closed candidate interview inbox response contract

- Status: Proposed
- Date: 2026-12-02

## Context

The owner-scoped interview inbox is a discovery endpoint, not an authorization
credential. Its server projection and OpenAPI schema already publish a small
allowlisted summary, but the browser validated only the fields it consumed. A
regression that accidentally added an external-operation ID, provider event ID, or
another private field could therefore be accepted and carried in the response object
without failing the candidate UI contract. The browser also accepted a zero state
version even though an actionable durable run must have a persisted positive version.

## Decision

Keep the existing endpoint and response version, but enforce the same closed shape at
the server, schema, and browser boundaries:

- The top-level page contains exactly `schema_version`, `items`, and `next_after`.
- Each item contains exactly the documented 13 fields: `run_id`, `state_version`,
  `phase`, `action_kind`, `title`, `event_id`, `employer`, `event_type`,
  `location`, `local_date`, `local_start_time`, `timezone`, and `status`.
- Inbox item `state_version` is a positive integer within SQLite's signed 64-bit range.
- The browser rejects the complete page before rendering any action control if the
  envelope or any item has missing, extra, malformed, or private fields.
- OpenAPI declares the top-level and item objects closed and publishes the positive
  state-version lower bound.
- Inbox selection remains discovery only; a candidate must load a fresh authenticated
  status/prompt and use the existing version-bound approval or reconciliation route.

## Consequences

Accidental response expansion cannot silently widen the candidate-facing data contract.
Private provider and operation identifiers fail closed instead of being ignored by the
browser. A malformed item rejects the whole page, avoiding a partially actionable inbox.
No new endpoint, database migration, provider call, or workflow mutation is introduced.

## Verification

Projection tests assert the exact item key set. OpenAPI tests assert both closed objects
and the positive version bound. Chromium regressions inject an external operation ID, a
provider event ID, an unknown item field, an unknown page field, and a zero state version;
none may render an action button. The PR test job checks out the immutable head SHA before
pytest and both coverage gates, then builds the candidate container from that same checkout.

## Safety

Tests use synthetic identifiers, temporary SQLite, loopback WSGI, and Chromium. The
inbox remains authenticated, read-only, no-store, and provider-independent. No
production credentials, real applications, outbound messages, or live calendar
operations are used.
