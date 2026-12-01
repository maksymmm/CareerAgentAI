# ADR 0119: Snapshot-consistent candidate schedule-action discovery

Status: accepted (candidate sandbox). Scope: the read-only event/action projection
introduced by ADR 0118.

## Context

Pending-action discovery reads the owned scheduling event and its indexed external
action in separate SQL statements. A concurrent provider/reconciliation process can
commit the terminal operation and event transition between those statements. Without
an explicit SQLite read transaction, the endpoint can combine the old event snapshot
with the new terminal ledger state and incorrectly return `outcome: none`. A candidate
could then miss an action that was pending at the start of the read.

## Decision

Open one explicit SQLite read transaction before loading the owned event. Read the
event, active-action pointer, and bounded pending-operation rows in that transaction.
Commit only after the complete projection has been validated; roll back on every
missing, malformed, conflicting, or otherwise failed read.

The connection remains opened with SQLite `mode=ro`. Discovery does not initialize
schema, mutate rows, invoke a provider, retry an action, or expose the operation ID.

## Consequences

- The event and operation lookup observe one database snapshot.
- A concurrent terminal write may wait for the bounded read transaction, but cannot
  create a mixed-time false `outcome: none` response.
- The regression coordinates an independent writer after the first SELECT and proves
  its commit remains blocked until discovery commits the read snapshot.
- This is a same-host SQLite transaction guarantee, not a multi-host distributed-lock
  or remote-provider guarantee.
