# ADR 0099: Candidate calendar action reconciliation parity

- Status: Proposed
- Date: 2026-11-29

## Context

The candidate schedule-action inbox already discovers owner-scoped active
`calendar.accept`, `calendar.decline`, and `calendar.reschedule` operations after
browser/runtime restart. The positive reconciliation endpoint initially accepted only
reschedule, leaving ambiguous accept and decline operations visible but without the
same candidate-facing recovery path.

## Decision

Allow the authenticated, version-bound positive reconciliation contract to accept all
three action kinds. The service maps the public action kind to the exact durable action
type and requires:

- the authenticated candidate to own the event;
- the event's active-action pointer to identify the durable operation;
- the operation to be in `RECONCILIATION_REQUIRED`;
- the operation type and exact payload field set to match the selected action;
- the current event version and complete source snapshot to match the prepared intent;
- the supplied SHA-256 fingerprint to match the operation ID, action type, and full
  durable payload;
- the no-network sandbox provider to return PRESENT evidence for the exact expected
  status and slot.

Only then may the local event transition and durable operation become succeeded.

## Safety boundary

The route accepts only `confirm_completed: true`. It does not accept a negative
attestation, does not execute or retry an action, and does not accept a provider event
identifier from the candidate. ABSENT or UNKNOWN provider evidence remains pending.
The dashboard renders untrusted values as text and validates the exact returned event
status, version, and slot.

This ADR covers operations whose active-action pointer is still present. A missing
pointer is not interpreted as absence or success; pointerless terminal-write recovery
requires its own deterministic operation discovery and evidence-binding contract.

## Consequences

- Candidate recovery parity now covers active-pointer accept, decline, and reschedule.
- Existing provider verification and exactly-once sandbox effects remain authoritative.
- Negative/no-effect retry continues to require the separate fresh-approval workflow.
- Pointerless accept recovery remains a follow-up; this change does not broaden that
  recovery surface.
