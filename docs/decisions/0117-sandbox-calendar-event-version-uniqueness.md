# ADR 0117: Enforce one sandbox calendar effect per source event version

## Status

Accepted for the no-network SQLite calendar provider.

## Context

The sandbox calendar provider currently binds durable effects to an operation ID. The
scheduling repository also uses an active-action pointer to serialize candidate actions.
Those controls are necessary, but a provider call made with a different operation ID
could still create a second effect for the same event version if it bypassed the
service-level claim or the pointer was lost or corrupted.

An event version represents one candidate-approved source snapshot. Accept, decline,
and reschedule are mutually exclusive transitions from that snapshot. A later action
is legitimate only after the event has advanced to a new version.

## Decision

Persist the source event ID and source version beside every sandbox calendar effect.
Within the provider's existing `BEGIN IMMEDIATE` transaction, reject any new operation
when an effect already exists for that event/version, before invoking the outcome plan
or recording an attempt. A unique SQLite index enforces the same invariant durably
across independent processes.

The original operation ID remains replayable and increments its replay counter. A
subsequent action from a newer event version remains valid. Existing sandbox effect
rows are backfilled from their durable event snapshots before the unique index is
installed; malformed snapshots or duplicate legacy event/version effects fail closed.

## Verification

Regression tests cover sequential duplicate operation IDs, mutually exclusive action
kinds, same-operation replay, a legitimate next-version reschedule, legacy schema
backfill, fail-closed legacy duplicates, and two independent OS processes racing with
different operation IDs. The losing process must create no intent, attempt, or effect
and must not invoke its provider outcome plan.

The evidence is limited to same-host file-backed SQLite and the no-network sandbox
provider. It does not claim multi-host distributed locking or real calendar behavior.
