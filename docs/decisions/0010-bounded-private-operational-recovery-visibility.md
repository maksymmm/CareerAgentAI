# ADR 0010: Bounded, privacy-preserving operational recovery visibility

## Status

Proposed for integration. Source PR exact-head CI passed; combined exact-head CI and release evidence are pending. Independent Codex review is unavailable because the review service reached its usage limit.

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

The SQLite operational probe accepts a validated limit from 1 to 500 (default 100).
Each status/source query fetches at most `limit + 1` rows and the combined result is
capped to the requested limit. Partial expression indexes cover failed, stale,
malformed and lease-expiry scans; required indexes are checked and inspection fails
closed rather than falling back to an unbounded sort. The HTTP response always carries
an explicit `truncated` boolean; a partial list is never presented as complete.

Expired non-terminal candidate execution leases are surfaced as
`candidate_execution_lease_expired`, distinct from generic stale-loop warnings.
Expired or malformed external-action leases are surfaced immediately as distinct error
issues; valid live leases suppress age-only false positives. Reconciliation-required
external actions remain visible as `external_action_reconciliation_required`.

The operational API derives stable opaque issue references with HMAC-SHA256 keyed
by the configured operator bearer token. It exposes only allowlisted action/status/phase/lease-state/expiry fields, a safe
malformed-data reason, a boolean indicating whether an error exists, and issue age.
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
The response is bounded and exposes a `limit`, but it is not cursor-based pagination;
`truncated: true` requires follow-up and the visible items must not be treated as
exhaustive. The HMAC key is derived with domain separation from the configured operator
bearer token and is never returned.
