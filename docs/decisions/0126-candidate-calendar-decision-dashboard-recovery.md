# ADR 0126: Candidate calendar decision dashboard and evidence-gated recovery

- Status: Proposed
- Date: 2026-12-01
- Scope: Candidate-owned calendar accept, decline, reschedule, and ambiguous-outcome recovery in the local sandbox

## Context

The version-bound candidate decision endpoint accepts explicit, owner-scoped actions and
uses a server-derived operation identity. A browser still needs to bind its controls to
the exact event snapshot, prevent a second action while the first is ambiguous, and
recover safely after reload. A 202 response must not become an invitation to blindly
repeat a calendar action.

## Decision

1. The dashboard enables accept, decline, and reschedule only after loading an owned
   event snapshot and discovering that no pending action exists.
2. Every new action requires an explicit checkbox and the exact snapshot state version.
   Reschedule timestamps carry an explicit UTC offset and must agree with the supplied
   IANA time zone. The browser validates this for usability, and the server independently
   enforces the wall-time/offset agreement with `zoneinfo`. Editing any reschedule field
   invalidates the previous checkbox attestation so it cannot authorize a different target.
3. The read-only `GET /v1/candidate/schedule-action?event_id=...` projection discovers
   one durable action after reload. It exposes only an allowlisted action/status/version
   summary, never operation IDs, provider IDs, raw payloads, or errors.
4. The dashboard blocks new actions while an operation is in progress or requires
   reconciliation. A prepared no-effect operation permits only an explicit retry of
   the same action and target.
5. The candidate reconciliation endpoint accepts the original version-bound intent
   and an explicit completed/not-completed attestation. The server independently checks
   PRESENT or ABSENT evidence through `SQLiteSandboxCalendarProvider` and
   `SchedulingService.resolve_reconciliation`. It never accepts a client-supplied
   provider event ID and never executes or retries a provider action.
6. Unknown, contradictory, stale, or malformed evidence fails closed. A verified
   no-effect result returns the same operation to PREPARED; a verified completion
   terminalizes the operation and applies or confirms the exact event transition.

## Consequences

- Browser reload cannot silently re-enable a conflicting action because pending state
  is rediscovered from the durable SQLite ledger.
- Candidate retries retain the original server-derived operation identity.
- Provider evidence remains the authority for reconciliation; candidate attestation
  alone is insufficient.
- The current implementation is deliberately sandbox-only. Production credentials,
  live calendar providers, real applications, and outbound messages are not used.

## Verification

The full Python 3.12 GitHub CI workflow on the final PR head must pass, including the
pytest-cov threshold and the independent two-decimal coverage CLI gate. Browser tests
must cover timeout-after-effect recovery across reload, verified no-effect retry,
stale snapshots, token changes, and timezone-bound rescheduling.
