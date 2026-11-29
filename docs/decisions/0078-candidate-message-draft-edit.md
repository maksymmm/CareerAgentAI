# ADR 0078: Authenticated candidate message draft editing

- Status: Accepted
- Date: 2026-11-28
- Scope: Candidate-approved outbound message workflow

## Context

ADR 0077 prevents a stale candidate approval prompt from authorizing a persisted
message draft that changed after the prompt was read. The candidate sandbox still
has no supported edit operation, so the existing regressions simulate a concurrent
SQLite writer. A complete candidate workflow needs a safe way to revise the subject
or body before the first send attempt without weakening prompt-bound approval.

## Decision

Expose an authenticated, version-bound
`PATCH /v1/candidate/runs/{run_id}/message-draft` operation.

- The request accepts only schema version, exact run state version, subject and
  body. Candidate identity is derived from bearer authentication; sender,
  recipient, message ID, thread ID, creation timestamp and reply parent are not
  accepted from the request.
- The API validates bounded header/body text and rejects unknown or duplicate JSON
  fields before calling the workflow.
- The service acquires the per-run execution lease for the supplied state version,
  requires the `message_approval` phase and a pending `approve_message` action,
  revalidates the current persisted draft and its run-derived provider identity, and
  refuses edits after any send operation has started.
- The communication repository performs a SQLite compare-and-swap against the
  complete expected draft identity/content and requires a null delivery-operation
  claim. Only subject and body may change.
- The service replaces the pending action with a prompt built from the edited
  persisted draft, clears any approved action, advances the state version and
  persists the new prompt under the same run execution lease.
- The edit path never invokes the communication provider. The previous fingerprint
  is invalidated; the candidate must reload and explicitly approve the new prompt.
- Keep the existing send-time exact-draft check as defense in depth.

## Consequences

The candidate can complete an edit/review/approve workflow without changing hidden
provider routing identity or reusing an old approval. Stale state versions, changed
draft snapshots, claimed drafts, non-message phases and post-send edits fail closed.
A successful edit advances the run version and requires a fresh prompt.

Service/SQLite regressions prove one delivery only after the refreshed approval.
Authenticated API tests cover strict body, owner and method boundaries. Chromium
covers editing, prompt invalidation, reload and the revised approval display. The
CI workflow now runs both pytest-cov and the independent two-decimal coverage CLI
threshold even when pytest fails (unless the job is cancelled).

All tests use synthetic message data, temporary SQLite, Chromium and the no-network
fake communication provider. No production credentials, real applications,
recruiter messages or live calendar mutations are used.
