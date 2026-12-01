# ADR 0111: Candidate decline pointerless process-crash recovery

- **Status:** Accepted
- **Date:** 2026-12-01

## Context

The candidate interview-decline workflow already recovers a provider-applied decline when the terminal external-action write fails, and separate-process tests cover a timeout-after-effect path. Those checks do not prove the harder boundary where the operating system terminates the API process after the sandbox provider has committed its effect and the scheduling event has transitioned to `declined`, but before the external-action operation reaches a terminal status.

At that point the event's active-operation pointer is already cleared. Recovery must discover the exact preceding-version operation without relying on that pointer and must not repeat the provider action.

## Decision

Add a spawned-process acceptance against one temporary file-backed SQLite database:

1. The child process executes the candidate-approved decline through the authenticated WSGI endpoint and the no-network SQLite sandbox calendar provider.
2. A test-only repository hook terminates the child with exit code 73 exactly when it attempts the `IN_PROGRESS -> SUCCEEDED` operation transition. The provider effect and the event transition have already committed; the operation remains `IN_PROGRESS` and the event pointer is null.
3. A fresh runtime discovers the deterministic operation bound to the authenticated candidate, event, and immediately preceding source version.
4. Pending recovery moves the ambiguous operation to reconciliation without executing the provider.
5. A false no-effect attestation is rejected because the durable sandbox ledger contains the effect. Matching PRESENT evidence completes the operation.
6. Replaying the original candidate approval returns the durable result without another intent, attempt, effect, or replay.

The test asserts one provider intent, one attempt, one decline effect, a zero replay count, the exact version-plus-one declined event, and a cleared active pointer.

## Consequences and limits

This proves the tested same-host, file-backed SQLite process-crash boundary for candidate interview decline. It does not claim power-loss durability, multi-host distributed locking, or consistency of a remote calendar provider. The test uses synthetic interview data, loopback HTTP, spawned local processes, and the no-network sandbox provider only.