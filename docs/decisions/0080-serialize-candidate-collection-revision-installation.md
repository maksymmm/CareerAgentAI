# ADR 0080: Serialize candidate collection revision trigger installation

- Status: Accepted
- Date: 2026-11-30
- Scope: SQLite owner-scoped candidate recovery pagination

## Context

The recovery cursor feature installs per-owner revision triggers from request-local
SQLite repository constructors. Concurrent candidate requests can initialize those
repositories at the same time. If each initializer reads the SQLite schema catalog
before acquiring a writer reservation, both connections can hold read locks while
attempting to upgrade to writes for the revision backfill and trigger DDL. SQLite
may reject that lock upgrade, surfacing as a generic HTTP 500 during otherwise
valid concurrent duplicate approvals.

## Decision

The revision-trigger installer starts an explicit `BEGIN IMMEDIATE` transaction
before creating the revision table, reading `sqlite_master`, backfilling owner
rows, or creating triggers. The repository's existing schema transaction commits
the installation. If the caller already owns a transaction, the installer does
not attempt a nested BEGIN and participates in the caller's transaction.

## Consequences

- Concurrent schema initializers queue at the writer reservation rather than
  performing competing read-to-write upgrades.
- The trigger backfill and DDL remain atomic within the repository's existing
  commit boundary.
- A SQL-trace regression asserts that the writer reservation precedes the schema
  catalog read.
- The end-to-end duplicate-approval regression requires one 200 response, one
  sanitized 409 conflict, one provider attempt, and one durable effect.
- This does not change the provider's idempotency contract or claim cross-host
  production durability; SQLite remains the local sandbox provider.
