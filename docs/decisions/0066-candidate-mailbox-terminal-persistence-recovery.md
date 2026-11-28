# ADR 0066: Candidate mailbox recovery after terminal persistence failure

- Status: Proposed
- Date: 2026-11-28

## Context

A candidate may explicitly approve one prepared recruiter message and the local SQLite
sandbox communication provider may commit its delivery effect successfully, while the
subsequent durable external-action transition from `in_progress` to `succeeded` fails.
The message is then durably outbound at the provider boundary, but the candidate run
must not treat the send as complete or retry it blindly.

Provider timeout tests exercise an ambiguous provider response. They do not prove this
distinct window in which the provider returned success and the local terminal status
write failed afterward.

## Decision

Add a Chromium acceptance using `RuntimeCandidateApp`, authenticated loopback WSGI,
the file-backed SQLite sandbox mailbox, and two runtime/browser sessions over the same
database.

- Start an owner-scoped candidate run and explicitly approve its application and exact
  recruiter-message draft through the browser.
- Inject a SQLite trigger that rejects only the
  `communication.send: in_progress -> succeeded` terminal status write.
- Require one successful provider attempt and one durable delivery effect while the
  external-action operation remains `reconciliation_required`.
- Restart the runtime and browser. Status reads must leave intent, attempt, delivery,
  replay count, and message direction unchanged.
- Keep reconciliation controls disabled until the candidate explicitly attests the
  delivered outcome for the observed run version.
- Reconcile through the authenticated candidate UI and require a complete candidate
  run, a succeeded communication operation, one provider attempt, one durable delivery,
  and zero provider replays.

The test uses the default deterministic-success SQLite sandbox mailbox. The injected
database trigger creates the terminal-write failure after the provider has committed;
no provider plan injection or live adapter is required.

## Safety and consequences

Only synthetic candidate/job/message data, temporary SQLite, loopback HTTP, and
Chromium are used. No production credentials, real applications, outbound recruiter
messages, network provider, or live calendar action is used. The change adds no
production adapter, schema migration, or new external-action route.
