# ADR 0076: Owner-scoped candidate employer-withdrawal recovery inbox

- Status: Proposed
- Date: 2026-11-30

## Context

The candidate-approved employer-withdrawal workflow persists a stable
`application.withdraw` operation before provider execution. A provider effect may be
confirmed while a later local application transition fails, or an operation may remain
ambiguous across a browser/runtime restart. The application detail endpoint is
owner-scoped, but candidates otherwise need to remember which application to reload.

The existing cross-run recovery inbox covers autonomous application-submission,
message-delivery and interview-response reconciliation. Employer withdrawal is a
separate application-tracker action with its own operation identity and explicit
approval contract.

## Decision

Add authenticated read-only
`GET /v1/candidate/withdrawal-recoveries`.

The projection opens the existing SQLite file read-only and pins application and
operation rows to one read snapshot. It first queries only applications owned by the
authenticated candidate in the eligible `applied`, `interview` and `offer` states,
using the owner/status/application-ID keyset index. For each bounded application
candidate it derives the same stable owner/application operation ID used by the
withdrawal service and fetches only those exact primary-key rows. It validates the
operation type, immutable application/provider-submission intent, status, successful
result binding and timezone-aware timestamps. For every discovered withdrawal it
also requires exactly one successful linked `application.submit` operation and
checks that the withdrawal's provider submission ID matches that durable result.
Foreign operation payloads are never loaded by this projection.

Each request scans at most 250 eligible owned applications. If a scan contains fewer
than the requested number of recovery items but more eligible applications remain,
the exclusive cursor advances to the last scanned application, not necessarily the
last visible item. Empty or sparse pages can therefore carry a continuation cursor;
the browser validates monotonic progress and allows the candidate to continue.

The response contains only application ID, source state version, application status,
coarse operation status, action kind and update timestamp. It omits operation IDs,
provider submission/withdrawal IDs, provider evidence, errors and private payloads.
A `succeeded` operation status is only a durable lifecycle hint: the projection does
not verify the provider ledger and does not claim that an employer was contacted.

The dashboard lets a candidate select an item only to reload the owned application
detail. This clears prior checkbox attestation. Any subsequent employer-withdrawal
request still requires the exact current application version and a fresh explicit
candidate confirmation; the existing service independently revalidates exact
provider evidence before advancing the local tracker.

## Safety and consequences

- The endpoint is read-only and performs no provider lookup, retry, application update,
  message send, or calendar mutation.
- Owner filtering happens in SQL before operation payloads are selected.
- Missing, foreign, malformed, rebound or contradictory owned operation state fails
  closed; private fields are never echoed.
- The projection is bounded and keyset-paginated, including sparse-page continuation.
- The workflow remains permanently backed by the no-network SQLite sandbox provider.
  No production credentials or real employer communication are used.
