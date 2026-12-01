# ADR 0093: Cross-process candidate reply execution recovery

## Status

Accepted for the candidate-approved sandbox reply workflow.

## Context

The reply execution API already uses a durable operation ID, a SQLite provider ledger,
and a bounded in-progress grace period. Existing tests prove concurrent requests from
separate service instances in threads and simulate timeout-after-effect. They do not
prove that independent operating-system processes share one live claim, or that a
process can terminate after the sandbox provider commits but before the external-action
terminal status is persisted.

Those are distinct crash/concurrency boundaries in the candidate-facing workflow.

## Decision

Add file-backed SQLite regressions using independently spawned Python processes.

The live-race test blocks the first process immediately before the provider write,
then submits the same approved reply from a second process. The second process must
observe the durable in-progress operation and return without invoking the provider.
After release, the first process completes the delivery.

The crash test terminates a child process with exit code 73 immediately after the
no-network SQLite provider commits its outbound delivery, before the service can
persist the operation's terminal status. A fresh runtime must observe the ambiguous
operation, age only the abandoned in-progress timestamp, and reconcile a delivered
outcome against the provider's durable evidence. Recovery must not call the provider
again.

## Consequences

- Independent processes share one deterministic operation identity and one live claim.
- The duplicate process returns HTTP 202 with in-progress status and does not invoke
  the provider.
- A provider effect committed before process death remains discoverable after restart.
- Evidence-backed recovery changes the external-action operation to succeeded and the
  application message projection to outbound without another provider attempt.
- Both scenarios require exactly one intent, one attempt, one delivery, and zero replays.
- The tests use synthetic .example.test messages, a temporary file-backed SQLite
  database, local child processes, and the no-network sandbox provider only.
- This proves the tested same-host SQLite process boundary; it does not claim
  multi-host distributed locking or power-loss durability.
