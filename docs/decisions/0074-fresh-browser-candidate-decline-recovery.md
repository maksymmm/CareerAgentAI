# ADR 0074: Fresh-browser candidate decline recovery after timeout-after-effect

## Status

Accepted as a production-readiness test contract.

## Context

The candidate interview-decline workflow persists a deterministic calendar
operation and can reconcile ambiguous outcomes from independent SQLite provider
evidence. The cross-runtime acceptance proves that a duplicate authenticated
request cannot create a second provider attempt. A separate browser lifecycle
boundary remains: an attestation held only in the first page must not be reused
after the runtime and browser are restarted, even though the durable pending
intent survives.

The runtime composition also needs a dedicated sandbox calendar outcome seam.
Application-submission outcomes and calendar outcomes are different provider
boundaries and must not share one ambiguous plan.

## Decision

Add an optional `calendar_outcome_plan` to `RuntimeCandidateApp`. The runtime
forwards it only when composing `CandidateScheduleDeclineWSGIApp`; application
workflow composition continues to use `sandbox_outcome_plan`.

Add a Chromium acceptance that:

1. starts an authenticated candidate runtime over a temporary SQLite database;
2. explicitly approves one owned proposed interview decline;
3. commits one sandbox calendar effect and returns `TIMEOUT_AFTER_EFFECT`;
4. checks the first browser's reconciliation attestation and confirms the controls
   become enabled;
5. closes the page, browser, runtime and WSGI listener;
6. starts a new runtime and browser over the same database with a provider plan
   that raises if another calendar attempt is made;
7. restores the exact pending owner/event/source-version intent while requiring
   the new browser's attestation checkbox to be unchecked and both reconciliation
   controls disabled;
8. requires a fresh explicit attestation, then reconciles independent provider
   evidence without invoking the second provider plan;
9. verifies one provider attempt, one decline effect, zero replays, one succeeded
   operation, and the exact version-plus-one declined event.

## Consequences

The candidate runtime now exposes deterministic calendar-provider fault injection
for sandbox integration tests without changing production defaults or coupling it
to application-submission behavior.

The browser test proves stale page state is not restored by a fresh browser session.
Both runtimes use the same temporary file-backed SQLite database and run in one test
process. This is not a separate-OS-process, host-crash, power-loss, production
calendar, or external-provider test.

Only synthetic interview data, authenticated loopback WSGI, Chromium, and the
no-network SQLite sandbox calendar provider are used. No production credentials,
real calendar changes, applications, or outbound messages are involved.
