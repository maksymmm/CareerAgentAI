# ADR 0102: Pointerless candidate accept recovery after terminal write failure

- Status: Accepted
- Date: 2026-11-30

## Context

A sandbox calendar provider can commit an accepted event and the scheduling repository
can clear its active-action pointer before the external-action repository records the
terminal succeeded status. If that final write fails, the operation is conservatively
left reconciliation_required, but the ordinary schedule-action inbox previously
required a non-null active pointer. The candidate could see neither the pending action
nor a safe way to finish reconciliation after a browser/runtime restart.

## Decision

Discover a pointerless acceptance only when all of the following hold:

- the event belongs to the authenticated candidate;
- the event is accepted at exactly source version + 1;
- its start, end and timezone still match the immutable source snapshot;
- exactly one calendar.accept operation is reconciliation_required and its durable
  payload binds the same event ID and source version;
- the source status was proposed or reschedule_requested; and
- the candidate's existing action fingerprint matches the exact operation ID, action
  type and full payload.

Partial JSON expression indexes bound the owner/event candidate scan and exact
event/version operation lookup. The operation lookup returns at most two rows because
a second match is sufficient to fail closed. The candidate projection exposes the
original source version/status and unchanged slot, but no operation ID, provider ID,
application ID or private payload.

Reconciliation re-reads the event and requires the exact accepted target version before
checking independent PRESENT evidence from the no-network SQLite sandbox provider.
It marks only the durable operation succeeded. It does not retry the provider, replay
the effect, recreate the cleared pointer or mutate the already-accepted event.

## Fail-closed cases

Pointerless in_progress, absent, duplicate, stale-version, malformed, mismatched,
foreign-owner and non-accept operations are not recoverable through this path.
Pointerful accept/decline/reschedule actions retain the existing active-pointer
validation. Negative/no-effect retry remains a separate fresh-approval workflow.

## Verification

Regression coverage injects a SQLite trigger that rejects only the terminal accept
success write after the provider effect and event transition. It then proves read-only
owner-scoped discovery, exact evidence reconciliation after runtime restart, one
provider attempt/effect, zero replays, duplicate-operation rejection, pointerless
in-progress rejection, expression-index use, and fail-closed behavior when the event
version advances between discovery and reconciliation. Chromium drives the candidate
dashboard through the same recovery path.
