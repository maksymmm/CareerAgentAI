# ADR 0078: Globally bounded owner-scoped withdrawal recovery scan

- Status: Proposed
- Date: 2026-11-30

## Context

The candidate withdrawal recovery projection promises a maximum of 250 eligible
owned applications per request. The original implementation queried each eligible
application status independently with its own `LIMIT 251`, then merged and sliced
the three result sets. That bounded each status query but could materialize up to
753 candidate rows in one request. It also sorted the merged set in Python.

## Decision

Use one keyset query over all eligible statuses:

- owner equality is applied in SQL;
- application ID is an exclusive keyset boundary;
- eligible statuses are a fixed, trusted SQL predicate;
- rows are globally ordered by application ID;
- the database returns at most `SCAN_LIMIT + 1` rows.

Add the partial index
`idx_applications_withdrawable_owner_id(user_id, application_id)`
with the same fixed eligible-status predicate. The index contains only
`applied`, `interview` and `offer` rows, allowing SQLite to satisfy owner
filtering, keyset range and ordering without scanning unrelated application
states or building a temporary sort B-tree.

The extra row remains the continuation sentinel. At most 250 rows are inspected
for operation identity and submission binding; the 251st only proves that a
later candidate page exists. Sparse pages continue to advance past the last
scanned eligible application when fewer than the requested number of recovery
items are visible.

The existing repository schema initializer creates the index idempotently for
existing databases when the candidate runtime initializes. The recovery endpoint
remains read-only and does not migrate or write storage during a GET.

## Consequences

- Candidate discovery has one globally bounded candidate query, not one limit
  per status.
- Query planning is regression-tested against the partial index and rejects a
  temporary ORDER BY B-tree.
- Owner isolation, one-snapshot application/operation reads, sparse keyset
  continuation and provider-free discovery remain unchanged.
- The index adds a small write/storage cost to application state changes.
