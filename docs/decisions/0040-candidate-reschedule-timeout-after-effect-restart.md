# ADR 0040: Candidate reschedule timeout-after-effect recovery across runtime restart

## Status

Accepted as a production-readiness regression contract.

## Context

The sandbox calendar provider can commit a reschedule effect and then raise
`TIMEOUT_AFTER_EFFECT`. The external-action operation remains
`reconciliation_required`, while the candidate's source event remains at its
approved version. Unit and same-runtime browser tests cover this outcome, and a
separate browser regression covers a later terminal-ledger persistence failure.
The missing acceptance was a complete browser and candidate-runtime restart
between the actual provider timeout and candidate reconciliation.

## Decision

Exercise the real SQLite sandbox calendar outcome plan through the candidate
dashboard and authenticated loopback WSGI boundary:

- The first runtime records exactly one `TIMEOUT_AFTER_EFFECT` attempt and one
  durable `calendar.reschedule` effect.
- The candidate event and operation remain in the exact source-version
  reconciliation state after the timeout.
- The first runtime and browser page are closed.
- A second independent runtime and browser session discover and restore the
  pending reschedule from durable SQLite.
- Discovery and pending restoration do not mutate the event, operation, attempt
  ledger, or provider effect.
- All reconciliation controls remain disabled until a fresh candidate
  attestation in the new browser session.
- Positive provider evidence completes the existing operation without invoking
  the second runtime's provider outcome plan.

## Invariants

- One provider attempt, one durable effect, and zero replays.
- The candidate approval is bound to the exact event source version and target.
- Browser attestation is not persisted across runtime/browser restart.
- Evidence lookup and pending discovery never invoke the provider execution plan.
- A successful reconciliation advances the event exactly once to version + 1.

## Verification

A Chromium acceptance uses synthetic schedule data, authenticated loopback WSGI,
temporary file-backed SQLite, and the no-network `SQLiteSandboxCalendarProvider`.
It closes the first runtime after the provider timeout, restarts an independent
runtime over the same database, requires fresh candidate attestation, and verifies
the terminal operation/event state plus one-attempt/one-effect/zero-replay ledger
invariants.

No production credentials, live calendar, external provider, or real candidate
data are used.
