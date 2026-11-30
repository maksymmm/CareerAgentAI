# ADR 0081: Cover every recovery-visible mutation in owner revision cursors

## Status

Accepted.

## Context

The employer-withdrawal recovery inbox uses a per-owner collection revision to reject a continuation cursor after the underlying owner-scoped collection changes. The revision is correct only if every persisted mutation that can change application eligibility, the successful submission binding, or the withdrawal operation also advances the affected owner's revision in the same SQLite transaction.

The revision triggers cover three source tables:

- `job_applications`;
- `application_external_actions`;
- `external_action_operations` rows whose action type is `application.submit` or `application.withdraw`.

A missing trigger can let a later page silently omit or misrepresent an item that changed after the first page.

## Decision

Keep the revision triggers transactional and test their mutation families as a matrix:

- application ownership transfer advances both the old and new owners;
- application deletion invalidates the former owner's cursor;
- submission-link deletion or rebinding invalidates the application owner's cursor;
- successful submission-operation mutation invalidates the linked owner's cursor;
- withdrawal-operation deletion invalidates the linked owner's cursor;
- an unbound or malformed submit/withdraw operation invalidates all existing owner cursors because the affected owner cannot be established safely.

Mutations that cannot be attributed to an owner must fail closed rather than leave a potentially stale cursor valid. Valid foreign-owner mutations remain isolated.

The test matrix is additive to the existing coverage for application eligibility changes, withdrawal-operation status transitions, same-owner stale-cursor HTTP responses, foreign-owner isolation, and Chromium first-page recovery.

## Consequences

- Cursor consistency is tested against every table whose rows contribute to the recovery projection.
- Owner transfer is explicitly treated as a mutation of both owner collections.
- Corrupt or unbound operation rows conservatively invalidate all existing cursors; this can cause extra reloads but cannot silently mix snapshots.
- Recovery discovery remains read-only and provider-free. The tests use temporary SQLite and synthetic IDs only.
