# ADR 0017: Separate-process candidate employer-withdrawal single-winner acceptance

- Status: Accepted
- Date: 2026-11-30

## Context

The candidate employer-withdrawal workflow already has:
- same-runtime concurrent approval coverage;
- independent RuntimeCandidateApp compositions with request-local SQLite connections;
- restart recovery and durable provider evidence;
- a no-network SQLite provider that binds the exact application and prior provider submission.

Those checks do not prove that two separate operating-system processes, each with
independent Python memory and provider objects, preserve the same single-winner
invariant while one provider callback is active.

## Decision

Add a spawned-process acceptance using two independent RuntimeCandidateApp instances
and authenticated loopback WSGI listeners over one temporary file-backed SQLite database.

- Hold the first process inside its sandbox withdrawal outcome plan after the durable
  operation has reached IN_PROGRESS.
- Start the second authenticated approval while the first provider callback remains
  held, then release the first provider so SQLite can serialize the competing claim.
- Return TIMEOUT_AFTER_EFFECT from the first process and forbid the second process's
  provider outcome plan from running.
- Permit the duplicate approval to return the existing conflict or the durable terminal
  winner, then replay the exact version + 1 result through the second process.
- Inspect the application, external-action, provider-attempt and provider-effect ledgers.

The invariant is one provider attempt, one withdrawal effect, zero provider replays,
one succeeded application.withdraw operation, one WITHDRAWN application transition,
and a cleared submission claim.

## Scope and limitations

The test uses the multiprocessing spawn context, separate WSGI servers, separate
RuntimeCandidateApp compositions, request-local SQLite connections, synthetic
application/submission data, and the no-network SQLite sandbox provider. It proves
cross-process coordination for this scenario; it does not claim power-loss, filesystem,
host, or production-employer durability.

No production credentials, real employer contact, real application submission,
outbound message, or calendar mutation is used.
