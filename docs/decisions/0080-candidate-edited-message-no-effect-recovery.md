# ADR 0080: Candidate edited-message no-effect recovery

## Status

Accepted for the no-network candidate sandbox workflow.

## Context

The candidate draft editor persists subject/body changes and replaces the prompt-bound
approval fingerprint. The sandbox mailbox can then confirm that a send attempt had no
effect. A restart must not restore either the approval that preceded the edit or the
approval consumed by the no-effect attempt. At the same time, the candidate must not
lose the exact edited message while the provider operation remains retryable.

## Decision

Keep the existing durable communication operation identity for the same message send.
A provider-confirmed `NO_EFFECT` returns the candidate loop to message approval with
the exact persisted draft and a new prompt fingerprint. A fresh explicit decision is
required before the same operation can be attempted again.

The acceptance test composes the authenticated draft editor, SQLite candidate state,
and SQLite sandbox mailbox across a full browser, WSGI listener, and runtime restart.
It rejects stale pre-edit and pre-send approvals, proves status and prompt reads do not
call the provider, and checks that the second attempt creates one delivery containing
the exact edited subject/body in both local and provider-side ledgers. The delivery
must have zero replays.

## Consequences

- Editing never sends a message.
- A confirmed no-effect result never causes an automatic retry.
- The operation ID remains stable; only a fresh approval reopens the failed operation.
- Provider attempts and delivery evidence remain durable across restart.
- The provider-side draft mirror is updated only at the approved delivery boundary.
- The test uses synthetic data, temporary SQLite, Chromium, and a no-network sandbox
  provider. It does not send real messages or use production credentials.
