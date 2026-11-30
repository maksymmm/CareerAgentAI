# ADR 0107: Cross-process calendar evidence serialization

- Status: Accepted
- Date: 2026-11-30

## Context

The SQLite sandbox calendar provider commits its attempt and calendar effect atomically.
Its evidence reader takes a SQLite writer reservation before reading the effect ledger.
Thread-level two-connection regressions cover writer contention, but they do not prove
that a separate operating-system process cannot observe false absence while an effect
insert is still uncommitted.

A false negative could let candidate reconciliation classify an in-flight calendar
acceptance as no effect and reopen the same operation.

## Decision

Use two independently spawned processes and separate SQLite connections over one
temporary file-backed database.

The writer installs a test-only SQLite trigger that calls a process synchronization
function after the calendar effect row is inserted. The callback pauses inside the
insert statement, while the writer transaction is still uncommitted. The verifier
process starts `verify_calendar_action()`; a SQLite trace callback confirms that it
attempts `BEGIN IMMEDIATE`, and the parent test requires that it cannot return while
the writer holds the transaction.

After the writer is released and commits, the verifier must return exact PRESENT
evidence for the accepted event. A fresh runtime must still observe one effect, one
successful attempt, and zero replays. Both provider instances must remain dry-run.

## Regression scope

The test uses synthetic candidate/event identifiers, temporary file-backed SQLite,
spawned local processes, and the no-network `SQLiteSandboxCalendarProvider`. The
trigger and synchronization callback exist only in the test database. No network
provider, production credential, real calendar, or employer contact is involved.

This proves process-level serialization for the tested local SQLite locking and
filesystem conditions. It does not prove multi-host distributed locking, network
provider consistency, or power-loss durability.

## Next

Extend the same spawned-process evidence proof to the sandbox communication provider.
The application submission process-level proof is tracked independently in PR #472.
