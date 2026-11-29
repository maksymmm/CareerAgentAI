# ADR 0077: Rebind candidate message approval after a persisted draft change

- Status: Accepted
- Date: 2026-11-29
- Scope: Candidate-approved outbound message workflow

## Context

The candidate approval fingerprint binds the submitted decision to the durable
pending action. The send boundary also compares the approved message details with
the persisted draft before calling the communication provider. However, if a draft
is edited after the candidate loads the approval prompt but before the approval POST,
the old prompt can still pass the state/action fingerprint check. The send boundary
then refuses the changed content, but only after the candidate decision has been
consumed and the run has entered the send phase.

## Decision

While holding the per-run execution lease, validate the candidate submission against
the durable prompt and then reload the exact persisted message before consuming an
`approve_message` decision.

- The persisted message must retain the run-derived message and thread IDs, creation
  timestamp, null reply parent and draft direction.
- Compare message ID, sender, recipient, subject and body with the candidate-visible
  action details.
- Missing or changed hidden provider identity retires the pending approval and fails
  the run closed; it is never treated as an editable message field.
- If the draft content changed, replace the pending action with a prompt built from
  the current persisted draft, clear any prior approved action, advance the state
  version, and persist the replacement under the same execution lease.
- Return the existing `409 approval_conflict` response. The candidate must reload
  the new prompt and explicitly approve its new fingerprint.
- Do not invoke the mailbox provider for the stale submission.
- Keep the send-time exact-draft comparison as a second fence against changes after
  approval validation. A missing message or a message no longer in draft state is
  rejected without provider I/O.

## Consequences

A stale prompt cannot authorize changed message content. A valid edit becomes
candidate-visible as a new immutable approval snapshot, and only a fresh approval
can send it. Hidden provider routing identity cannot be changed through this rebind;
a missing message, changed thread, timestamp or reply parent fails closed.
Regressions change each of sender, recipient, subject and body between
prompt retrieval and approval, verify the state-version/fingerprint advance, then
approve the refreshed prompt and prove exactly one provider delivery.

The current candidate sandbox does not expose a draft-edit endpoint. The tests
simulate an editor changing the persisted SQLite draft between prompt read and
approval POST. A future edit endpoint must update the draft and pending prompt under
the same execution lease and preserve this approval contract.

All tests use synthetic message data, temporary SQLite and the no-network fake
communication provider. No outbound recruiter message or production credential is
used.
