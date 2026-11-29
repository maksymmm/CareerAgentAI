# 0094 — Candidate schedule-action dashboard discovery

Status: accepted

## Context

The authenticated candidate API now exposes a bounded, owner-scoped, read-only projection of active calendar accept, decline, and reschedule operations. A browser reload can otherwise leave a candidate without a clear way to inspect an action that is still in progress or requires reconciliation.

## Decision

- Add a distinct recovery inbox inside the candidate schedule section.
- Load only the authenticated owner's bounded keyset pages from `GET /v1/candidate/schedule-actions`.
- Validate the closed action/status vocabulary, exact source event version, event snapshot, and target interval before rendering.
- Render untrusted values only through text nodes.
- Clear list, cursor, selection, and detail whenever the bearer token changes.
- Keep this unit discovery-only. It does not execute, retry, accept, decline, reschedule, reconcile, or call a provider.
- Keep operation IDs, provider event IDs, application IDs, and owner IDs out of the browser projection.

## Consequences

Candidates can inspect active or ambiguous calendar operations after browser/runtime restart without manually constructing API requests. Pagination remains bounded and the browser validates the projection independently. Provider execution and evidence-backed reconciliation remain separate follow-up work; no calendar effect is triggered by discovery.

Chromium regression coverage uses synthetic SQLite events and asserts owner isolation, exact version/target display, private-identifier redaction, token-change clearing, and byte-for-byte database stability. No real calendar, production credential, network provider, or candidate notification is used.
