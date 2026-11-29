# 0093 — Candidate schedule action inbox

Status: accepted

## Context

Candidate calendar operations can outlive a browser request or process. The candidate needs a safe way to discover active or ambiguous accept, decline, and reschedule actions without replaying a provider call.

## Decision

- Expose a bounded authenticated GET projection for active schedule actions.
- Filter by candidate owner in SQLite before decoding operation payloads.
- Read event and operation state from one read-only SQLite snapshot.
- Validate the exact active pointer, operation identity, event version/source slot, and reschedule target.
- Return only candidate-safe event/target details; never expose operation, provider, application, or owner identifiers.
- Keep discovery read-only and separate from any provider reconciliation or execution.

## Consequences

Browser/runtime restart no longer hides an active calendar operation from the candidate. The endpoint performs no provider I/O, writes, retries, or calendar changes. Regression tests cover owner isolation, malformed foreign payloads, keyset pagination, exact event binding, tamper rejection, read-only byte stability, and index selection.
