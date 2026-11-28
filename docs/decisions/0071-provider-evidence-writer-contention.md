# ADR 0071: Fail-closed provider evidence under SQLite writer contention

- Status: accepted for the no-network SQLite sandbox providers
- Date: 2026-11-28

## Context

Application submission, mailbox delivery, and calendar actions all reconcile ambiguous
external outcomes from provider-side evidence. A negative observation is safety-critical:
returning ABSENT_CONFIRMED while a provider effect is still being committed could reopen
the same operation and permit a duplicate consequential action.

The providers already serialize evidence reads with SQLite BEGIN IMMEDIATE and reject
lookups made inside an existing transaction. The prior application tests also injected
a synthetic lock error, but that did not prove the behavior against a real independent
SQLite writer. Mailbox and calendar evidence had no equivalent real-contention proof.

## Decision

Keep the existing writer-reservation contract and prove it end to end for all three
sandbox providers:

1. A writer runtime opens its own SQLite connection and enters the provider outcome plan
   while holding BEGIN IMMEDIATE, before the attempt/effect transaction commits.
2. A second runtime uses an independent connection with a zero busy timeout and performs
   the corresponding evidence lookup.
3. The lookup must fail closed with the provider-specific busy error. It must not return
   ABSENT_CONFIRMED, mutate workflow state, retry the provider, or create a replay.
4. After the writer is released, the lookup must observe the committed outcome exactly:
   PRESENT after TIMEOUT_AFTER_EFFECT, or ABSENT_CONFIRMED after
   INTERRUPTED_BEFORE_EFFECT.
5. The existing reconciliation contract then completes the ambiguous effect or permits
   one fresh explicit retry after confirmed absence. The final ledger contains one
   effect at most and zero replays.

The same acceptance is implemented for application submission, communication delivery,
and calendar actions. It uses independent SQLite connections and synchronization events,
not a mocked BEGIN statement or a synthetic exception.

## Consequences

- A lock conflict is inconclusive, never proof of absence.
- Provider evidence remains read-only and does not invoke an outcome plan or external
  action.
- After the writer commits, a fresh lookup can distinguish a durable effect from a
  confirmed no-effect outcome.
- The SQLite busy handler bounds lock waiting; tests set busy_timeout to zero so the
  contention boundary is deterministic and fast.
- Real network providers must map lock/contention, timeout, eventual consistency, and
  lookup failures to UNKNOWN unless they can independently prove the exact outcome.
- This decision adds no live adapter, credential, network call, or schema migration.

