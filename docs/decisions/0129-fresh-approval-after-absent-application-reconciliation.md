# ADR 0129: Require fresh approval after confirmed no-effect application reconciliation

- Status: Accepted
- Date: 2026-12-02

## Context

An ambiguous application submission can be reconciled against authoritative sandbox
provider evidence. When the provider confirms `ABSENT_CONFIRMED`, the external-action
operation becomes retryable. The previous candidate approval, however, authorized only
the original attempt. Automatically continuing the loop would silently reuse that
approval for a second provider call.

The recovery boundary also spans multiple durable writes: provider evidence and the
external-action operation may already be resolved while the candidate-run snapshot or
submission claim has not yet advanced.

## Decision

After confirmed no-effect reconciliation:

1. Revalidate provider absence, including when a prior recovery already moved the
   external-action operation to `PREPARED`.
2. Release only the matching application submission claim. Repeating the release is
   safe when the row is already unclaimed, but a claim belonging to another operation
   or run remains a conflict.
3. Clear the previous `approved_human_action` and return the run through
   `APPLICATION_PREPARE` to a new `APPLICATION_APPROVAL` prompt.
4. Bind the new decision to the current state version and action fingerprint.
5. Do not execute another provider attempt until the new approval is submitted.

The immutable application artifact, candidate snapshot, application ID, and stable
provider idempotency key remain unchanged across the retry.

## Consequences

- A confirmed no-effect result cannot trigger an unattended second submission.
- Replaying the prior approval is rejected by state-version/action-fingerprint fencing.
- A candidate may decline the new approval without leaving a stale submission claim.
- Recovery after a partial claim-release/snapshot-write sequence is idempotent and
  rechecks provider evidence before continuing.
- Sandbox tests can assert one no-effect attempt before reapproval and exactly one
  additional effect-producing attempt after reapproval.

## Scope

This decision applies to candidate application submission reconciliation. It does not
authorize production submissions, outbound messages, or live calendar mutations.
