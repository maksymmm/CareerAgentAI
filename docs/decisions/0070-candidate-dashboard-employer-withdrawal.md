# ADR 0070: Candidate dashboard employer-side withdrawal confirmation

- Status: Proposed
- Date: 2026-11-28

## Context

The candidate-approved sandbox employer-withdrawal API and durable provider
workflow exist, but the candidate dashboard exposes only read-only application
tracking. Calling the API manually does not complete the candidate-facing
workflow or prove that the browser preserves the explicit approval boundary.

A provider-backed employer withdrawal is consequential even in the sandbox
contract. It must remain distinct from a local tracker-only status change, use
the exact application version the candidate inspected, and never retry
automatically after a stale or uncertain result.

## Decision

Add a separate employer-side withdrawal panel to the application detail view.

- Enable the panel only for an owned application in applied, interview, or
  offer status.
- Require a separate checkbox confirmation before enabling the action button.
- Submit only the application ID, the exact displayed state version, and the
  literal confirmation flag. The browser never supplies a provider submission
  ID or withdrawal operation ID.
- Accept only the exact response shape with status=withdrawn, state version
  equal to the displayed version plus one, and provider_status=confirmed.
- Refresh the application tracker after success.
- If application history reveals a newer state version than the displayed detail,
  invalidate the checkbox attestation and disable the action until detail is reloaded.
- Clear stale action controls after conflicts or uncertain responses and require
  a fresh owner-scoped read; do not retry automatically.
- Keep the existing tracker-only withdrawal separate from this employer-side
  sandbox action.

The browser invokes only the authenticated candidate sandbox route backed by
SQLiteSandboxApplicationWithdrawalProvider.

## Consequences

The candidate-facing dashboard now exposes the separately approved sandbox
withdrawal workflow without introducing a live employer adapter. Chromium
coverage proves the confirmation gate, one durable provider effect, the
withdrawn tracker state, and read-only recovery after a new runtime/browser
session. No production credentials, real applications, employer contact,
messages, or calendar mutations are used.
