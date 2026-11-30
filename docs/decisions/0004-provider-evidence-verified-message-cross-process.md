# ADR 0004: Cross-process communication evidence fails closed

Status: accepted (candidate sandbox). Scope: durable message send and reply evidence.

## Decision

The SQLite sandbox communication provider acquires a writer lock before classifying a
delivery as present or absent. A delivery is ABSENT_CONFIRMED only when the lock was
acquired and the complete lookup finished without finding a delivery row. If the lock
cannot be acquired, the lookup fails, or a delivery row cannot be joined to a valid
outbound message, the provider returns UNKNOWN. Callers must not translate an
inconclusive lookup into permission to retry a consequential action.

The lock is released before evidence is returned. A lookup attempted inside an
existing transaction remains a contract error, because nested evidence reads could
observe an incomplete caller-owned unit of work.

## Verification

A spawned writer process pauses in an SQLite AFTER INSERT trigger after inserting a
delivery row but before commit. An independent verifier with zero busy timeout must
return UNKNOWN, never confirmed absence. A second verifier with a bounded busy timeout
must remain blocked while the writer owns the transaction and return the exact PRESENT
outbound message only after commit. The test also checks distinct process IDs, dry-run
mode, one successful attempt, one durable delivery, and zero replays. Additional regressions corrupt the intent\nfingerprint, remove its intent row, change the stored message direction, and remove\nthe delivery table; each case must return UNKNOWN.

## Consequences

- SQLite lock contention and provider lookup failures fail closed as UNKNOWN.
- A committed delivery cannot be mistaken for absence while another process is writing.
- A definite absence is available only after a serialized, successful lookup.
- The proof is limited to the tested local SQLite locking and filesystem conditions;
  it does not establish distributed locking or network-provider consistency.
- The sandbox performs no network I/O and sends no real recruiter message.
