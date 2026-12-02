# ADR 0123: Cross-process arbitration for accept and decline actions

## Status

Accepted

## Context

Candidate accept and decline requests can originate from separate browser tabs,
workers, or service processes. Both requests may read the same proposed event and
persist different prepared operation IDs before either reaches the calendar adapter.
The action claim must therefore arbitrate at the durable event boundary, not rely on
an in-process mutex or a provider-specific idempotency key.

## Decision

Use the scheduling repository's SQLite `BEGIN IMMEDIATE` transaction and
version/status/active-operation compare-and-swap as the single winner selector.
Only the operation that atomically claims the expected event version may call the
calendar provider. A losing operation is durably classified as failed before any
provider attempt. The winner's event transition and active-pointer release remain
the existing atomic completion operation.

The acceptance regression starts independent spawned Python processes, one attempting
accept and one attempting decline for the same synthetic proposal. Both processes are
held immediately before claim acquisition, then released together. The test uses the
durable no-network `SQLiteSandboxCalendarProvider` and verifies one succeeded
operation, one failed operation, one provider attempt/effect, zero replays, event
version 2, and a cleared active pointer.

## Consequences

The test proves same-host, file-backed SQLite process serialization for this code
path. It does not claim distributed locking across hosts or power-loss durability.
Human approval remains mandatory, and no production calendar credentials or real
calendar actions are used.
