# ADR 0109: Validate direct sandbox communication delivery inputs

- Status: Accepted
- Date: 2026-12-01
- Scope: SQLite sandbox communication provider

## Context

The communication service requires a persisted draft before it prepares a send
operation. The SQLite sandbox provider is also a public durable-effect boundary,
however, and its inherited adapter methods can be called directly. The provider
previously converted any supplied message direction to OUTBOUND, so a direct caller
could turn an inbound message into a delivery or use an already-outbound message with
a new operation ID. A confirmed no-effect attempt could also be followed by an
outbound-shaped retry that was not a new candidate-approved draft.

## Decision

Before a new durable delivery is created, the provider requires a validated
CommunicationMessage whose direction is DRAFT. INBOUND messages are always rejected.
An OUTBOUND message is accepted only when the same operation already has a matching
durable delivery, in which case the provider returns that stored effect as an
idempotent replay. The existence of that delivery is checked before the transaction
and rechecked under BEGIN IMMEDIATE; a concurrent deletion or missing effect cannot
turn an outbound snapshot into a new delivery.

The provider rejects malformed message objects and unsupported action names with
PreDeliveryCommunicationError. Rejected inputs do not invoke the outcome plan or
create intent, attempt, or delivery rows.

## Consequences

- Direct provider calls cannot promote inbound content into outbound delivery.
- A completed delivery remains safely replayable using either the original DRAFT or
  the returned OUTBOUND message.
- A confirmed NO_EFFECT attempt cannot be retried by changing the message direction;
  retry requires the original draft intent and the existing explicit approval path.
- The communication provider remains no-network and uses only its local SQLite ledger.
