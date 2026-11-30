# ADR 0077: Read withdrawal recovery while a provider claim is live

- Status: Proposed
- Date: 2026-11-30

## Context

The candidate employer-withdrawal recovery inbox is a query-only SQLite projection.
Its production-readiness contract must include behavior while another process is
inside the sandbox provider's write transaction, not only after a restart or after
the provider has completed.

A live provider call is represented by a committed `IN_PROGRESS` external-action
operation while the provider owns its independent SQLite write transaction. Candidate
discovery must remain a read-only observation and must not wait for provider release,
invoke a second provider plan, or alter the durable attempt/effect ledger.

## Decision

Add a separate-operating-system-process acceptance with two authenticated WSGI
runtimes and independent SQLite/provider objects sharing one temporary database.

The writer process is held inside the sandbox provider after the durable operation
has reached `IN_PROGRESS`. While that write transaction is still held, the reader
process calls `GET /v1/candidate/withdrawal-recoveries`.

The test requires the read to finish within a bounded local deadline, return the
candidate-owned application and coarse `in_progress` status from the committed
snapshot, and omit operation/provider identifiers. The read must leave the
application version, operation status, provider attempt count and provider effect
count unchanged. The reader's provider plan must never execute.

After the read completes, the writer is released and finishes the existing
`TIMEOUT_AFTER_EFFECT` path. The final durable state must contain one provider
attempt, one effect, zero replays, one successful withdrawal and one version
increment.

## Safety and scope

- Uses synthetic application/submission data, loopback HTTP and temporary SQLite.
- Uses only `SQLiteSandboxApplicationWithdrawalProvider`; no network adapter exists.
- The inbox remains GET-only and performs no provider lookup, retry or mutation.
- This acceptance proves the tested rollback-journal read behavior while a writer
  holds a reserved transaction; it is not a power-loss or production-provider claim.
