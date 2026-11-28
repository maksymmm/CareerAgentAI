# ADR 0072: Owner-scoped candidate recovery inbox

- Status: Accepted
- Date: 2026-11-28

## Context

The candidate dashboard can list owner-scoped run snapshots and filter them by one
lifecycle phase. A candidate with several active runs must nevertheless select a phase
and inspect the runs individually to discover which ones are waiting for provider
reconciliation after a restart. The operator issues API is not a candidate workflow
surface and must not be reused as one: it exposes operational identifiers, details
and sanitized internal errors under a separate bearer credential.

The candidate recovery list must remain read-only. It must not reveal provider
operation IDs, provider evidence, prepared payloads or internal errors, and it must
not retry an application, message or calendar action.

## Decision

Add authenticated `GET /v1/candidate/recovery-items` with bounded keyset pagination.
The projection reads only the three reconciliation phases from the existing
`autonomous_career_loops` table. It issues one bounded query per phase so each probe
can use the existing `(owner_user_id, phase, run_id)` index, then merges at most
`limit + 1` rows per phase into one deterministic run-ID page.

Every query filters by the trusted authenticated owner in SQL before any selected
payload is decoded. Each owned row must have a matching run ID, phase and durable
version, a valid timestamp, and the exact pending action kind for its reconciliation
phase. Malformed owned data fails closed. Foreign rows, including malformed foreign
payloads, are not parsed.

The response is a closed allowlist containing only:

- `run_id`
- `state_version`
- `phase`
- `action_kind`
- `updated_at`

No operation ID, provider identifier, evidence, payload, title, detail or error is
returned. The candidate sandbox can load and paginate this inbox and select a run
for inspection. Selection does not call a provider or submit a reconciliation
decision. Existing version-bound, explicitly attested reconciliation routes remain
the only candidate workflow controls.

The projection opens existing SQLite storage read-only and performs no migration,
write, lease acquisition or provider call.

## Consequences

- Candidates can discover their pending application, message and interview
  reconciliations from one owner-scoped list after browser or runtime restart.
- The API is distinct from the operator-only operational issues endpoint.
- Three bounded indexed probes avoid a cross-tenant full-table scan and preserve
  deterministic keyset pagination across the three reconciliation phases.
- The public contract contains no internal operation IDs or provider evidence.
- The dashboard only selects a run; it does not weaken existing approval or
  reconciliation gates.
- Regression tests cover owner isolation, malformed foreign and owned rows,
  version/action binding, pagination, read-only storage, index usage, WSGI auth,
  OpenAPI and Chromium selection.
