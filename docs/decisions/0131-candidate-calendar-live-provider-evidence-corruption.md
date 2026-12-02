# ADR 0131: Candidate calendar live-provider discovery and evidence corruption

- Status: Proposed
- Date: 2026-12-02
- Scope: Candidate-facing calendar action discovery and reconciliation over the local SQLite sandbox

## Context

A candidate may reload the dashboard while a separate process is still executing a
calendar action. The action intent and external-action claim are durable before the
provider callback begins, while the provider attempt/effect transaction may still be
uncommitted. The candidate must be able to inspect the pending action without blocking
the live provider or mistaking an uncommitted effect for a terminal outcome.

After an ambiguous provider result is committed, reconciliation must also reject
persisted evidence whose event identity no longer matches the candidate-owned event.
Neither a positive nor a negative candidate attestation can repair corrupted provider
evidence.

## Decision

1. Keep pending-action discovery read-only and owner-scoped. It may expose the coarse
   `in_progress` lifecycle state while another process holds the provider write
   transaction, but it must not invoke the provider, wait for the provider callback,
   or mutate the action/event state.
2. Treat provider evidence as authoritative only after its complete event identity is
   checked against the durable action intent and current candidate-owned event.
3. Map malformed or identity-conflicting evidence to a sanitized HTTP 409 for both
   `completed=true` and `completed=false`; candidate attestation alone never turns
   invalid evidence into PRESENT or ABSENT_CONFIRMED.
4. Preserve the durable reconciliation-required operation and source event snapshot
   after rejected claims. Do not increment attempts, create another effect, or replay
   the provider during evidence-only reconciliation.

## Consequences

- A candidate can see that an action is still in progress after browser/runtime
  separation without gaining an execution or retry control.
- A corrupted provider event identity cannot advance the local schedule event or
  terminalize the external action.
- The guarantee is exercised for accept, decline and reschedule using spawned
  processes, temporary file-backed SQLite and the no-network sandbox provider.
- This is not a production calendar integration or a filesystem/power-loss guarantee.

## Verification

Require the full Python 3.12 GitHub Actions workflow on the exact PR head, including
pytest-cov >=90% and the independent two-decimal coverage CLI gate. The spawned-process
test must prove discovery completes while the provider transaction is held, then prove
both contradictory reconciliation claims fail closed after the provider effect commits
with a corrupted event identity.
