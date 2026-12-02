# ADR 0130: Recover confirmed-absence application reconciliation across crash windows

- Status: Accepted
- Date: 2026-12-02

## Context

A candidate may reconcile an ambiguous application submission after the sandbox
provider authoritatively confirms that no effect occurred. Recovery spans multiple
durable writes owned by separate repositories:

1. The external-action operation is moved from reconciliation-required to prepared.
2. The matching saved-application submission claim is released.
3. The candidate-run snapshot advances to application preparation.
4. The loop continues and persists a new approval prompt.

A process can terminate between any two steps. The provider observation and claim
release may therefore be durable while the candidate snapshot still says that
reconciliation is pending. A later process must not infer that the old approval is
still valid or issue another provider attempt.

## Decision

Keep each write independently durable and make the recovery sequence replayable:

- Recheck authoritative ABSENT_CONFIRMED evidence whenever a stale reconciliation
  snapshot is retried against an operation already in PREPARED.
- Permit claim release to be repeated only when the application is already fully
  unclaimed; never clear a claim owned by another operation or run.
- Persist the candidate snapshot with its execution-owner and state-version fencing.
- If the snapshot has advanced to APPLICATION_PREPARE but the new prompt was not
  persisted, recover only through the authenticated continue route.
- Require a new state-version/action-fingerprint-bound approval before another
  submission attempt.

## Verification

Failure-injection regressions simulate process termination:

- after the claim-release transaction commits but before the candidate snapshot write;
- after the APPLICATION_PREPARE snapshot commits but before the loop continues to
  persist the new approval prompt.

After reopening the same file-backed SQLite database, recovery must revalidate provider
absence, keep the first no-effect attempt as the only attempt until fresh approval,
reject the stale approval, and create exactly one effect only after a new approval.

## Consequences

The multi-write workflow remains recoverable without pretending the writes are one
atomic transaction. Each crash boundary has an explicit replay entry point, while
provider evidence, submission-claim ownership, and candidate approval remain fenced.

This decision applies only to the no-network sandbox application provider. It does not
authorize production submissions, employer contact, outbound messages, or calendar
mutations.
