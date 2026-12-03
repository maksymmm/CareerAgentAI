# ADR 0139: Owner-scoped external-action execution leases with fencing

## Status

Accepted for the isolated implementation branch; exact-head CI and independent review are required before integration.

## Context

The external-action lifecycle previously treated every persisted `IN_PROGRESS` operation as an abandoned execution. A bounded timestamp grace avoids stealing a recently started operation, but it does not prove that the original worker is still alive. A long provider call can outlive a fixed grace, while a delayed worker can attempt to persist an outcome after another process has begun recovery.

A safe lifecycle must distinguish a live execution from an abandoned one and prevent a stale owner from committing a result after ownership has changed.

## Decision

The SQLite external-action repository now stores an execution owner, lease expiry and monotonically increasing fencing token.

- Claiming a `PREPARED` operation atomically changes it to `IN_PROGRESS`, records a unique owner, sets a future expiry and increments the fencing token.
- A concurrent caller observes a still-live lease and returns the existing `IN_PROGRESS` operation without invoking the provider or changing its status.
- A worker renews its file-backed lease from a separate SQLite connection while the provider call is active, but only until a configured maximum execution duration.
- Terminal success, definite failure and ambiguous outcomes are committed only when operation ID, owner, fencing token and unexpired lease all match.
- Generic lifecycle transitions cannot clear any persisted lease metadata; only the fenced finish path or atomic expiry-reconciliation path may leave `IN_PROGRESS`.
- An expired lease, or a legacy `IN_PROGRESS` row without lease metadata, is atomically moved to `RECONCILIATION_REQUIRED`. Explicit operator recovery refuses to classify a still-live lease as abandoned and waits for the same atomic expiry predicate.
- Reconciliation never calls the provider. A confirmed no-effect decision returns the operation to `PREPARED`; the next deliberate execution receives a higher fencing token.
- Additive schema initialization upgrades existing operation tables without deleting or rewriting their durable intent, result or history.

The existing provider idempotency key remains the stable operation ID. The fencing token protects local durable ownership; it is not substituted for the provider idempotency key.

## Consequences and limits

A stale worker cannot overwrite a newer owner or a reconciled operation. A live duplicate cannot prematurely classify a running provider call as abandoned. If the provider remains blocked beyond the maximum execution duration, heartbeat renewal stops and the lease expires. If the lease expires while the provider is still executing, the terminal write is rejected and the operation remains or becomes reconciliation-required; the system does not automatically replay the provider call.

Heartbeat renewal uses a separate connection to the same file-backed SQLite database. In-memory SQLite is intentionally not treated as supporting cross-thread lease renewal. This is a single-host SQLite coordination contract, not a distributed lock for independent hosts or network filesystems. Provider-side idempotency and authoritative reconciliation remain necessary.

## Verification

The regression suite covers thread and spawned-process service instances, live lease renewal, duplicate observation without a second provider call, bounded heartbeat expiry, recovery without replay, rejection of operator recovery while a lease is live, fenced terminal writes, legacy unleased rows, malformed lease metadata, monotonic fencing, stale-owner completion rejection, additive upgrade of an existing SQLite schema, and an explicitly verified no-effect retry that preserves the stable provider idempotency key while advancing the fencing token. Full Python 3.12 CI must pass both the pytest-cov and independent two-decimal coverage gates on the exact PR head.
