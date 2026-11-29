# ADR 0082: Candidate interview reconciliation intent

- Status: Accepted for the no-network candidate sandbox
- Date: 2026-11-28

## Context

After an ambiguous interview/calendar response, the candidate dashboard can refresh
run status and submit a version-bound reconciliation observation. The existing
reconciliation panel, however, only displays generic guidance. The candidate must
switch to another screen to reconstruct which employer, event and local time the
pending action concerns. The ordinary approval prompt is intentionally limited to
application, message and interview approval actions; it is not the reconciliation
intent contract.

## Decision

Add authenticated, read-only
`GET /v1/candidate/runs/{run_id}/interview-reconciliation-intent`. It returns a
closed allowlist bound to the exact durable run version, phase, action kind and
schedule-event identity. The projection checks trusted owner metadata before parsing
the private JSON payload, validates the persisted version and the event binding, and
returns only event ID, employer, local date/time, timezone and a fixed instruction.

The internal external-action operation ID, provider event ID, private payload,
provider evidence and error details are never returned. SQLite is opened read-only;
the endpoint acquires no execution lease, performs no provider lookup, and changes no
workflow state.

The candidate dashboard loads the intent after a successful status refresh. It
validates the exact response shape and version, renders values with textContent, and
does not enable the reconciliation attestation until the intent is available. Run,
token or state-context changes invalidate the request generation, clear the displayed
intent, and disable all reconciliation controls.

The existing POST reconciliation contract remains unchanged and continues to require
a separate explicit candidate attestation and expected state version.

## Consequences

- A candidate can identify the exact pending interview response after browser/runtime
  restart without exposing provider or operation identifiers.
- A stale or foreign run cannot disclose another candidate's event context.
- Malformed owned snapshots fail closed; foreign payloads are not decoded.
- Intent reads are byte-stable, read-only observations and cannot trigger calendar I/O.
- Chromium and HTTP regressions prove the UI cannot attest before the exact intent
  loads and clears it when the run context changes.
