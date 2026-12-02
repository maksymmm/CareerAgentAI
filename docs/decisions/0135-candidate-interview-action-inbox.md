# ADR 0135: Owner-scoped candidate interview-action inbox

- Status: Proposed
- Date: 2026-12-02

## Context

After a browser reload, a candidate may have an interview approval or an ambiguous
interview-response reconciliation pending in a durable career-loop run. The existing
run-status collection exposes only minimal phase flags; requiring candidates to page
through every run and infer which ones need interview attention is an incomplete
recovery workflow. Operational issue references are private operator diagnostics and
must not become candidate-facing action credentials.

## Decision

Add authenticated, read-only
`GET /v1/candidate/interview-actions?limit=25&after=...`.

- Derive the candidate owner exclusively from the bearer resolver.
- Query only that owner's `interview_approval` and
  `interview_reconciliation` phase rows using separate equality ranges on the
  composite `(owner_user_id, phase, run_id)` index. Each phase CTE is capped at
  `limit + 1`; one snapshot-consistent `UNION ALL` query orders those bounded streams
  by run ID and retains only the global `limit + 1` prefix. This avoids an unbounded
  sort for a multi-phase `IN` query and prevents phase-transition races between reads.
- Read the existing SQLite database in read-only mode; do not initialize storage,
  mutate snapshots, acquire execution leases, or contact the calendar provider.
- Require the projected phase to match the serialized phase and the pending action
  kind to match the phase exactly.
- Reject duplicate JSON members, non-finite constants, malformed action details,
  unexpected detail keys, missing required fields, and invalid state versions.
- Return the run ID and observed state version plus a small allowlisted event summary.
  Never return the durable external operation ID or provider event ID.
- Keep the inbox cursor as a range cursor, never an ownership credential.
- Treat inbox selection as discovery only. The candidate must load the current
  approval prompt; approve/decline and reconciliation continue through their existing
  authenticated, state-version-bound endpoints.

## Consequences

The candidate can rediscover interview work after reload without knowing a run ID.
Pages are bounded by the existing owner/phase index and the public maximum of 100.
A malformed row in the selected owner page fails closed rather than being silently
omitted. The inbox does not resolve an ambiguous provider outcome and cannot authorize
or replay a calendar action.

## Safety

Regressions use synthetic candidate/run/event identifiers, temporary SQLite, and
loopback WSGI/Chromium only. No production credentials, live calendar providers,
real calendar changes, applications, or outbound messages are used.


## Additional persisted-time integrity

The inbox is a candidate-visible projection of persisted schedule state, so valid
JSON and a closed field set are not sufficient. Approval and reconciliation rows
must contain a real ISO calendar date, a canonical seconds-precision local
wall time, and a resolvable IANA timezone. Approval rows must also bind the
explicit start/end UTC offsets to an actual occurrence in that timezone.
Ambiguous fall-back times are accepted only when the stored offset selects a
real fold; reconciliation rows without an explicit offset reject ambiguous
fall-back times. Nonexistent spring-forward times, mismatched offsets, partial
end timestamps, and non-positive intervals fail closed.

The browser independently rejects impossible calendar dates, malformed wall
times, and unknown IANA zones before rendering an inbox item. Discovery remains
read-only and never authorizes or executes an action.


The candidate runtime image installs the IANA timezone database and performs a
build-time `ZoneInfo("Europe/Berlin")` check, so the persisted-time validation
does not depend on an undeclared host image package.
