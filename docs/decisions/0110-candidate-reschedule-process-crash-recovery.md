# ADR 0110: Candidate reschedule recovery after an OS-process crash

Status: Accepted as a production-readiness regression contract  
Date: 2026-11-30

## Context

The candidate reschedule workflow already proves same-process cross-runtime
single-winner behavior and browser/runtime restart after a provider timeout.
Those tests do not prove the crash window in which the calendar provider has
committed its durable effect but the candidate API process exits before it can
persist the external-action terminal state or advance the schedule event.

## Decision

Add a deterministic acceptance using two spawned Python processes. Each process
hosts an independent authenticated WSGI application, request-local SQLite
connections, and its own no-network sandbox calendar provider object. They share
only a temporary file-backed SQLite database and explicit multiprocessing
synchronization primitives.

The first process holds the provider outcome plan after the durable operation
has entered IN_PROGRESS. A second process submits the same owner/event/source
version/target approval and must receive the running result without invoking its
provider plan. The first process then commits one successful sandbox reschedule
effect. An injected provider subclass calls os._exit(73) immediately after the
provider commit returns, before the candidate API can persist operation success
or transition the schedule event.

The parent expires only the dead process's sidecar lease. The second process
discovers the exact pending operation, classifies the stranded IN_PROGRESS row
as reconciliation-required, verifies PRESENT provider evidence, and completes
the source-version-plus-one event transition. Replaying the original approval
returns the durable winner without another provider attempt.

## Invariants

- One durable intent and one provider attempt.
- One reschedule effect and zero provider replays.
- The event remains at the approved source version until evidence reconciliation.
- A live duplicate observes the durable operation and cannot enter its provider plan.
- A dead process's expired lease does not authorize provider replay.
- Recovery requires the exact owner, event, source version, target slot, and PRESENT
  provider evidence.
- Successful recovery advances the event exactly once and clears its active claim.

## Scope and safety

The acceptance uses synthetic interview data, loopback HTTP, spawned local Python
processes, temporary SQLite, and the no-network SQLite sandbox calendar provider.
It proves the tested same-host process-crash boundary only. It does not claim
multi-host distributed locking, power-loss durability, filesystem fault tolerance,
or behavior of a network calendar provider. No production credentials, real
calendar, real application, or outbound message is used.
