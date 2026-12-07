# ADR 0010: Bounded, privacy-preserving operational recovery visibility

## Status

Accepted after exact-head CI and in-repository review. Independent Codex review was unavailable because the review service reached its usage limit.

## Context

The operational issues endpoint reads durable external-action and candidate-loop
state. An unbounded scan can consume excessive SQLite work as the database grows.
Returning raw run and operation identifiers, or persisted exception text, also
exposes candidate/provider metadata to an operator client that only needs to
prioritize and diagnose recovery work.

The operator needs explicit visibility into expired candidate execution leases
and provider operations that require reconciliation, without an endpoint that
changes workflow state or invokes a provider.

## Decision

The SQLite operational probe bounds the rows returned by each source query and the
combined result to at most 100 actionable issues by default. It returns an internal
truncation marker when either source query or the combined result exceeds the bound. The HTTP response
translates that marker to `truncated: true`; a partial list is never presented as
complete.

Expired non-terminal candidate execution leases are surfaced as
`candidate_execution_lease_expired`, distinct from generic stale-loop warnings.
Reconciliation-required external actions remain visible as
`external_action_reconciliation_required`.

The operational API derives stable opaque issue references with HMAC-SHA256 keyed
by the configured operator bearer token. It exposes only allowlisted action/status/
phase/lease fields, a boolean indicating whether an error exists, and the issue age.
Raw candidate/run/operation identifiers and persisted exception text are omitted.
The endpoint remains authenticated, read-only, and `no-store`.

## Consequences

- Operational result sets have a deterministic upper bound and explicitly disclose truncation.
- Operators can distinguish expired execution leases from ordinary stale loops.
- Opaque references remain stable for the same operator credential and change when
  that credential changes.
- Candidate/provider identifiers and arbitrary persisted exception text are not
  serialized into the operational response.
- Inspection performs no provider calls and no durable workflow mutation.

## Limits

The opaque reference is a correlation handle, not an authorization token or a
recovery capability. The endpoint does not expose a mutation or retry operation.
The returned result set is bounded but not paginated; SQLite may still inspect more
rows to satisfy the filtered query. A truncated response requires operational
follow-up rather than treating the visible items as exhaustive. The HMAC key is
derived from the configured operator bearer token and is never returned.
