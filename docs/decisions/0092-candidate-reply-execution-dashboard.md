# 0092 — Candidate reply execution dashboard

Status: accepted

## Context

The candidate communication API now connects a version-bound reply approval to the SQLite no-network provider. The browser dashboard currently stops at the approval receipt, so the candidate cannot complete the sandbox workflow without manually constructing authenticated API requests.

## Decision

- Keep preview approval and provider execution as separate steps.
- Require a second explicit confirmation in the dashboard before calling the strict execution endpoint.
- Read execution state through the read-only projection after approval and after browser reload.
- Validate the exact operation identity, reply, parent, thread, state version, and action fingerprint before rendering provider state.
- Disable further send controls after a durable delivery is observed.
- Expose positive/negative reconciliation controls only for `reconciliation_required`; require a separate confirmation and let the server verify provider evidence.
- After confirmed no-effect, reload the incremented draft version and require a fresh approval before another execution.
- Clear preview and execution state whenever the bearer token changes.

## Consequences

The candidate can complete synthetic inbound import → owner-scoped inbox → reply draft → exact preview → version-bound approval → second send confirmation → sandbox execution → durable status/reconciliation from the browser. Browser reload restores the exact preview and execution status without replaying the provider. A delivered operation is read-only and cannot be sent again from the dashboard. Ambiguous operations remain blocked until provider evidence is checked; no-effect recovery requires fresh approval.

Chromium coverage asserts one intent, one attempt, one delivery, zero replays, and durable delivered state after browser reload. All operations use synthetic `.example.test` messages, temporary SQLite, and the no-network sandbox provider. No real inbox, production credential, network provider, or real outbound message is used.
