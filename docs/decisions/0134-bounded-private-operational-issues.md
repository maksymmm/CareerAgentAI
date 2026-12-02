# ADR 0134: Bounded private operator issue visibility

## Status

Proposed; exact-head CI and independent code/security review are required before merge.

## Context

The read-only operational issue endpoint could return every failed, ambiguous, and stale
operation in one response. It also serialized durable run and operation identifiers and
included persisted provider error text after basic secret redaction. Redaction alone does
not prevent a provider response from containing candidate IDs, event IDs, or other
private values.

Candidate execution leases were visible only as a generic stuck-loop warning. Operators
could not distinguish an expired lease from an ordinary unclaimed stale run or malformed
lease metadata.

## Decision

- Bound issue responses to a default page size of 100, a maximum of 200, and an offset
  maximum of 10,000. Return total count, `has_more`, and `next_offset`.
- Replace raw durable identifiers with a domain-separated HMAC reference keyed by the
  authenticated operator bearer token. The same operator credential gets a stable
  reference; different credentials get different references.
- Serialize only `status`, `phase`, and `execution_lease_state` from issue details.
  Do not expose persisted errors, candidate IDs, provider IDs, event IDs, or operation IDs.
- Classify expired and malformed candidate execution leases as distinct error-level
  operational issue types. Active leases remain excluded from stuck-work reports.
- Keep the endpoint GET-only, authenticated, read-only, and `no-store`.

## Verification

Regression coverage includes bounded pagination, invalid/duplicate pagination values,
token-bound HMAC references, absence of private IDs and error text, OpenAPI's closed
public schema, expired/malformed/live lease classification, and exact PR-head checkout.
The full Python 3.12 CI suite must pass with both the pytest-cov 90% gate and the
independent two-decimal coverage CLI gate.

## Limits

Offset pagination is a best-effort view across independent requests; new issues can
change ordering between pages. HMAC references are pseudonymous correlation handles,
not authorization tokens or candidate-facing identifiers. The endpoint does not execute,
retry, resolve, or mutate any operation or lease.
