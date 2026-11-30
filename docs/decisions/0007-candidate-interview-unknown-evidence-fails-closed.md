# ADR 0007: Fail closed on UNKNOWN candidate interview evidence

## Status

Accepted for the sandbox candidate workflow; exact-head CI and independent review are
required before integration.

## Context

The candidate interview reconciliation endpoint accepts a version-bound claim that a
calendar acceptance completed or that no calendar effect occurred. The shared
\`SchedulingService\` already verifies the durable operation against the calendar
provider, and the autonomous loop converts inconclusive provider evidence into a
sanitized candidate conflict. Existing route tests exercised a fake loop, but did not
prove the full production-composition WSGI path, durable calendar ledger, schedule
claim, and candidate state remained unchanged together.

## Decision

Exercise the complete candidate workflow through \`RuntimeCandidateApp\` and its
authenticated WSGI routes using only temporary SQLite and the no-network
\`SQLiteSandboxCalendarProvider\`.

The deterministic provider first records one acceptance effect and raises
\`TIMEOUT_AFTER_EFFECT\`. Its verifier then returns \`UNKNOWN\`. Both candidate claims
(\`completed=true\` with the exact provider event ID and \`completed=false\` without an
ID) must return sanitized HTTP 409 \`approval_conflict\` without changing the durable
run version, schedule event, active operation pointer, operation status, attempt
history, or effect ledger.

After the verifier becomes authoritative \`PRESENT\`, a contradictory no-effect claim
must still conflict. The same pending action may then resolve as completed, with one
provider attempt, one durable effect, and zero replays.

## Invariants

- Candidate identity is derived from the authenticated bearer resolver.
- Reconciliation is bound to the observed durable state version.
- \`UNKNOWN\` is neither positive nor negative evidence.
- A conflict does not mutate the candidate phase/version, schedule event, or operation.
- No retry or new calendar effect is authorized by an inconclusive observation.
- A later authoritative \`PRESENT\` resolves the same operation without replay.
- Provider mode remains dry-run; no network calendar adapter is configured.

## Verification

The exact PR head must pass the full Python 3.12 GitHub Actions test suite with
\`pytest-cov --cov-fail-under=90\` and the independent
\`python -m coverage report --precision=2 --fail-under=90\` gate.

## Limits

This acceptance proves the local SQLite sandbox and candidate HTTP contract. It does
not claim multi-host distributed locking, remote calendar-provider consistency, or
power-loss durability.
