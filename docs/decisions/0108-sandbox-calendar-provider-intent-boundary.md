# ADR 0108: Validate sandbox calendar action intent before durable writes

## Status

Accepted

## Context

The scheduling service validates candidate action eligibility and checks the event
version before calling a calendar adapter. The SQLite sandbox provider is also a
durable idempotency boundary, however, and its inherited adapter methods construct
results with dataclass replacement rather than enforcing the scheduling transition
graph. A direct provider call could therefore persist an accept, decline, or reschedule
against a terminal or otherwise ineligible source event. A forged internal delivery
result or a source version with no room for the subsequent SQLite-backed state
transition could also create a durable provider effect that the candidate workflow
cannot safely commit.

## Decision

Before opening `BEGIN IMMEDIATE`, the SQLite sandbox calendar provider validates:

- the canonical operation identifier and supported action;
- the action-specific allowed source statuses;
- the source version has signed-64-bit headroom for the candidate state transition;
- immutable event identity and lifecycle timestamps are unchanged;
- the provider event identity is preserved or is the sandbox-generated identity;
- accept/decline retain the exact approved slot; and
- reschedule output matches the exact normalized target slot supplied to the provider.

Invalid input raises `PreCalendarActionError` before an intent, attempt, or effect row
is written. This preserves the external-action service's definite-pre-effect cleanup
path rather than misclassifying invalid local input as an ambiguous provider result.

## Verification

Focused regressions call the public sandbox adapter methods with ineligible source
states and maximum SQLite versions, and exercise forged internal results and
reschedule-slot substitution. Every rejected case must leave zero intent, attempt,
and effect rows, no provider call record, and no open transaction.

The implementation is limited to the no-network SQLite sandbox provider. It does not
claim validation for remote calendar integrations or distributed provider semantics.
