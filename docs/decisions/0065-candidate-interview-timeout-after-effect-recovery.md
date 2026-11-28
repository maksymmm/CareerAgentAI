# ADR 0065: Candidate interview timeout-after-effect recovery across runtime restart

## Status

Accepted as a sandbox production-readiness acceptance contract.

## Context

The candidate runtime composes a durable SQLite calendar provider whose outcome plan can
record a calendar effect and then raise a timeout. The external-action ledger must retain
an ambiguous operation, and a later runtime must reconcile it from independently read
provider evidence without executing the provider again. Unit tests of the provider or
resolver alone do not prove that the candidate approval workflow, runtime composition,
HTTP boundary, browser controls, and durable ledgers preserve this invariant together.

## Decision

Add a Chromium acceptance that drives the actual candidate runtime through application,
message, and interview approval using synthetic data and the local SQLite sandbox
providers. The calendar plan returns TIMEOUT_AFTER_EFFECT for the approved interview.

After the first runtime closes, a second runtime opens the same database. The test verifies
the persisted reconciliation phase and state version, obtains PRESENT evidence through
a separate SQLite calendar-provider instance, and loads the candidate dashboard in a fresh
browser page. The candidate records the independently observed provider event ID through
the existing version-bound reconciliation POST.

The acceptance requires exactly one calendar attempt, one durable effect, zero provider
replays, no invocation of the second runtime's calendar outcome plan, and a final accepted
event at version 2. It also requires the durable candidate run to reach its complete phase.

## Consequences

The test covers the boundary between candidate approval, ambiguous provider outcomes,
SQLite persistence, runtime restart, independent provider verification, and browser
reconciliation. It does not claim power-loss durability or exercise a real calendar
provider. The environment factory keeps network providers and consequential actions
disabled; all identities and event data are synthetic, and HTTP remains on loopback.
