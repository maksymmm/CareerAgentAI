# ADR 0103: Cross-process pointerless candidate accept recovery

- Status: Accepted
- Date: 2026-11-30

## Context

ADR 0102 proves that a candidate can discover and reconcile a pointerless calendar
accept after the provider effect and accepted event transition committed but the
terminal operation-status write failed. The existing regression covered a fresh
runtime/browser session, but did not prove that the writer process had exited before
another process opened the same database.

## Decision

Use two independently spawned operating-system processes and one temporary file-backed
SQLite database:

1. The writer process performs the approved accept through the no-network SQLite
   sandbox provider while a trigger rejects the terminal succeeded write.
2. It verifies the durable operation is reconciliation_required, the event is
   accepted at source version + 1, the active pointer is cleared, and exactly one
   provider attempt/effect exists with zero replays.
3. The writer process exits.
4. A separate reader process opens a new RuntimeCandidateApp, discovers the
   owner-bound pointerless item, and reconciles only after exact PRESENT sandbox
   evidence.
5. The reader process verifies the operation is succeeded while the accepted event
   version and cleared pointer remain unchanged, with one attempt/effect and zero
   replays.

The test uses the spawn process context so the second runtime does not inherit the
writer's Python objects or SQLite connection. Only the database path crosses the
process boundary.

## Safety and limits

The test uses synthetic candidate/event IDs, a temporary SQLite file, and the local
SQLite sandbox provider. It does not use network providers, production credentials,
real applications, recruiter messages, or live calendars.

This proves process-restart recovery under the tested SQLite filesystem/runtime
conditions. It is not a claim about power-loss durability, filesystem corruption,
multi-host storage, or a production calendar provider.

## Verification

The full Python 3.12 GitHub Actions workflow must pass on the exact PR head, including
the pytest-cov threshold of at least 90% and the independent two-decimal coverage CLI
threshold of at least 90%. Independent code and security review are required before
merging the stacked change.
