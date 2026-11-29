# ADR 0083: Candidate message reconciliation intent

- Status: Accepted for the no-network candidate sandbox
- Date: 2026-11-28

## Context

After a communication provider timeout, the candidate can refresh run status and
submit a version-bound delivery observation, but the reconciliation panel only shows
generic guidance. A fresh browser does not restore the exact sender, recipient,
subject and body that were durably prepared for the ambiguous send. The candidate
must verify the exact message rather than infer it from an older approval prompt.

## Decision

Add authenticated, read-only
`GET /v1/candidate/runs/{run_id}/message-reconciliation-intent`. The projection
checks the trusted owner column before decoding the private run payload, then binds
the stored run ID, durable version, message-reconciliation phase, pending action kind
and message ID. It validates sender, recipient, subject and body, recomputes the
content SHA-256, and returns a closed candidate-safe allowlist.

The internal external-action operation ID, provider message ID, provider evidence,
private workflow payload and internal errors are never returned. SQLite is opened
read-only; the endpoint takes no execution lease, performs no provider lookup, and
does not mutate workflow state.

The candidate dashboard loads the intent after status. It validates the exact schema,
run ID, state version and content digest, renders the message via textContent, and
keeps attestation disabled until the intent is available. Run, token or state-context
changes invalidate the request generation, clear the message and disable controls.

The existing POST message-reconciliation contract remains unchanged and continues
to require an independent candidate attestation and expected state version.

## Consequences

- A candidate can inspect the exact message after browser/runtime restart.
- Foreign or malformed run state cannot disclose message content.
- A content digest mismatch fails closed before candidate attestation is enabled.
- Reads are byte-stable, read-only observations with no provider call or retry.
- HTTP, OpenAPI, SQLite and Chromium regressions cover the boundary.
