# ADR 0067: Fence duplicate candidate message approvals across runtimes

- Status: Accepted
- Date: 2026-11-28

## Context

The candidate message approval endpoint delegates to a request-local loop and a
SQLite-backed communication service. The candidate prompt is bound to the exact
durable run version and action fingerprint, but the complete runtime boundary also
needs evidence that a duplicate approval from another runtime cannot reach the mailbox
provider while the first worker is delivering the approved message.

A provider-only idempotency test does not prove that the candidate API, durable run
version, external-action lease, communication service, SQLite mailbox, and application
workflow compose correctly.

## Decision

Add an authenticated WSGI regression using two independent RuntimeCandidateApp
instances over one file-backed SQLite database.

- Start one synthetic candidate workflow and approve its application through the
  published candidate approval endpoint.
- Read the exact message approval prompt and submit its fingerprint and state version.
- Pause the first request immediately before the SQLite sandbox mailbox writes its
  delivery effect.
- Submit the same approval from a second runtime and require HTTP 409 before a
  second provider call.
- Release the first request and require the candidate run to complete.
- Reopen a third runtime and verify the terminal run state without another provider
  action.
- Inspect the durable operation, intent, attempt, delivery, replay, and outbound
  message records directly.

## Consequences

The candidate-facing HTTP/runtime composition now has a regression for duplicate
message approval across independent runtime instances. The test proves one mailbox
provider call, one durable attempt, one delivery, zero replays, and a restart-stable
completed candidate run.

This complements the provider-boundary external-action concurrency coverage. It does
not claim that a real mailbox provider offers transactional or idempotency guarantees;
the proof is limited to the local SQLite sandbox adapter and candidate runtime.

All data and provider effects remain synthetic and local to the no-network SQLite
sandbox. No production credentials, real applications, recruiter messages, or live
calendar actions are used.
