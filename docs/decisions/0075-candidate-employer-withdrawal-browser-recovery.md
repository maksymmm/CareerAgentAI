# ADR 0075: Candidate employer-withdrawal recovery after browser restart

- Status: Accepted
- Date: 2026-11-28

## Context

The candidate dashboard already requires explicit approval for employer-side
withdrawal, and the service tests cover confirmed no-effect retry and
timeout-after-effect reconciliation. The dashboard acceptance had not yet
proved that a candidate can safely recover the full workflow after both a
no-effect result and a provider effect whose local tracker projection fails.

The browser must not preserve a prior checkbox attestation across a new
session. A provider effect must not be repeated merely because the candidate
application tracker did not reach its terminal state.

## Decision

Add a Chromium acceptance over temporary file-backed SQLite with three
independent candidate runtime/browser sessions.

1. The first explicit candidate approval receives NO_EFFECT. The application
   remains applied, no provider effect exists, and the operation is failed.
   The dashboard clears the stale application view and does not retry.
2. After a runtime/browser restart, the candidate reloads the owned application
   detail and explicitly approves again.
3. The second provider attempt returns TIMEOUT_AFTER_EFFECT, committing one
   withdrawal effect. An injected SQLite trigger rejects the subsequent local
   application tracker transition. The durable operation is succeeded, the
   provider effect is present, and the tracker remains at its source version.
4. After removing the trigger and restarting the runtime/browser again, the
   candidate must reload the application and provide a fresh explicit
   confirmation. The service reuses the succeeded operation and verifies its
   existing provider evidence; it must not invoke a third provider attempt.
5. The tracker advances exactly once to withdrawn at source version + 1.

The durable invariants are two provider attempts (one confirmed no-effect and
one timeout-after-effect), one withdrawal effect, zero replays, one succeeded
application.withdraw operation, and one version-3 WITHDRAWN tracker row.
The test outcome plan fails if attempt three is requested.

## Consequences

The candidate-facing workflow now has browser-level regression coverage for
explicit no-effect retry after restart and recovery after a committed provider
effect whose local tracker projection initially fails. Each browser session
must re-read the owner-scoped application and check the confirmation again.
The acceptance uses only synthetic application/submission data, temporary
SQLite, authenticated loopback WSGI, Chromium, and the no-network
SQLiteSandboxApplicationWithdrawalProvider. It does not contact an employer
or perform a real application change, and it does not claim separate-process
or power-loss durability.
