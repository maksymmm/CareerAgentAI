# ADR 0073: Cross-runtime candidate interview-decline recovery

## Status

Accepted as a production-readiness test contract.

## Context

The candidate-approved interview-decline API already persists a deterministic
`calendar.decline` operation and can reconcile ambiguous provider outcomes from
independent SQLite evidence. The remaining integration risk is duplicate approval
arriving through a second independently composed API instance while the first
sandbox provider call is active, followed by timeout-after-effect recovery.

A service-level idempotency test alone does not prove that the authenticated HTTP
boundary, request-local SQLite composition, pending-intent projection, and
provider-evidence reconciliation preserve the same single-winner invariant.

## Decision

Add an authenticated loopback acceptance with two independent
`CandidateScheduleDeclineWSGIApp` instances and separate WSGI listeners sharing
one temporary file-backed SQLite database.

The first instance claims the deterministic operation and enters its sandbox
calendar outcome plan. The test holds that callback until the second authenticated
instance has received the identical candidate approval. The first provider then
commits one decline effect and returns `TIMEOUT_AFTER_EFFECT`.

The acceptance requires both approvals to remain ambiguous rather than invoking a
second provider attempt. The second instance then:

1. restores the exact owner/event/source-version pending intent;
2. performs independent provider-evidence reconciliation with explicit candidate
   attestation;
3. returns the same completed result for an exact retry of the original approval.

The second instance's provider outcome plan raises if called. Durable assertions
require one attempt, one decline effect, zero replays, one succeeded operation,
and the exact declined event at source version plus one.

## Boundaries

Both API instances and loopback servers run in one test process but create independent
request-local SQLite connections. This is not a separate-OS-process, host-crash,
power-loss, production-calendar, or external-provider test.

The test uses synthetic interview data, temporary SQLite, and the no-network
`SQLiteSandboxCalendarProvider`. It does not use production credentials, modify a
real calendar, send messages, or submit applications.
