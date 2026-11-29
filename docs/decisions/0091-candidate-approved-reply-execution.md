# ADR 0091: Candidate-approved sandbox reply execution

## Status

Proposed; implementation is isolated in a stacked feature pull request.

## Context

The candidate communication workflow already persists owner-scoped inbound messages,
reply drafts, exact parent/reply fingerprints, and a version-bound approval receipt.
That receipt alone must not silently become an external action. A candidate needs a
separate, explicit send confirmation, and retries must not reuse stale consent or
replay an uncertain provider effect.

The SQLite sandbox provider is deliberately no-network. The workflow must remain safe
across concurrent requests, browser/runtime restart, and provider outcomes whose response
is lost.

## Decision

- Derive a stable operation ID server-side from the authenticated owner, reply ID, and
  approved action fingerprint. Never accept a client-selected provider idempotency key.
- Require the exact approved state version and fingerprint plus a literal second
  `confirm_send: true` before execution.
- Revalidate the persisted parent, thread, `in_reply_to`, and reverse sender/recipient
  binding at the service and provider boundaries. The SQLite provider reloads the exact
  parent snapshot after acquiring its write lock.
- Use the shared durable external-action service for atomic claims, a bounded live-call
  grace period, and single-winner concurrent execution.
- Return a read-only execution projection. Duplicate requests for a succeeded operation
  return its durable result without calling the provider again.
- A definite no-effect failure is reopened only after `ABSENT_CONFIRMED` evidence. The
  old approval is atomically invalidated and the same operation ID requires a fresh
  explicit approval before another attempt.
- An ambiguous outcome remains reconciliation-required. Reconciliation is bound to the
  approved state version and action fingerprint; positive and negative outcomes must
  match the sandbox provider's durable evidence.
- A stale `in_progress` operation is promoted to reconciliation only after the shared
  grace period. Pending reads never mutate state and recovery never blindly replays the
  provider.

## Consequences

The API now covers draft → preview → approval → explicit execution → durable status and
provider-evidence reconciliation. The dashboard still needs dedicated execute/reconcile
controls and browser-level end-to-end coverage. All current execution tests use synthetic
`.example.test` messages, temporary SQLite, and the no-network sandbox provider. No real
inbox, production credentials, network provider, or live message is used.

## Verification

Require the full Python 3.12 GitHub Actions workflow on the exact final commit, including
both the pytest-cov and independent two-decimal coverage gates at 90% or higher. Request
`@codex review` and `@codex security review` for the exact head. Do not merge before
independent review and exact-head coverage pass.
