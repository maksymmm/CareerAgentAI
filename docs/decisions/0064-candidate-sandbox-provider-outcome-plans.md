# ADR 0064: Scripted outcomes for all candidate sandbox providers

## Status

Accepted.

## Context

The candidate runtime already composes durable SQLite sandbox providers for
application submission, mailbox delivery and calendar actions. The runtime exposed
an injectable outcome plan only for application submission, however. The communication
and calendar providers accepted their own deterministic plans but the composition
constructed them with their default-success behavior. Consequently, an authenticated
candidate workflow could not use the runtime composition to exercise mailbox or
calendar no-effect, interruption-before-effect, and timeout-after-effect recovery.

## Decision

Expose separate optional `sandbox_communication_outcome_plan` and
`sandbox_calendar_outcome_plan` arguments alongside the existing
`sandbox_outcome_plan` on `RuntimeCandidateApp` and
`build_candidate_sandbox_app_from_env`.

Thread all three plans through direct runtime starts and request-local candidate
loops into the corresponding SQLite sandbox provider. Validate every supplied plan
as callable before opening durable storage. Each provider retains its own outcome
enum and receives its stable operation ID and 1-based attempt number. An omitted
plan keeps the provider's existing default-success behavior.

## Consequences

Candidate integration tests can now drive the complete authenticated runtime through
deterministic ambiguous and no-effect provider outcomes without replacing composition
internals. Application, communication and calendar failure/recovery paths remain
separately scriptable and cannot accidentally share one provider's outcome vocabulary.

This is sandbox-only behavior: all three adapters remain local SQLite providers with
no network access, production credentials, real applications, outbound messages or
live calendar mutations. The new arguments are optional and preserve existing callers.
