# Operational recovery console

The read-only operator console is served by OperationalWSGIApp at
GET /operator/recovery. It is a static shell; it does not embed credentials or
authorize data access. The browser calls the existing authenticated
GET /v1/operational/issues endpoint only.

## Access and handling

- Serve the operational WSGI app behind TLS and the deployment's operator access
  controls. The page itself is not a substitute for network-level access control.
- Paste the 32–4096 character ASCII bearer token into the password field. The page
  keeps it only in the current DOM/session, sends it in the Authorization header,
  uses credentials omit, and does not write browser storage. Clear the field or
  reload the page to discard it.
- Inspection is bounded: stale threshold 1–604800 seconds, limit 1–500. Always
  heed the truncated indicator. The client also enforces a 1 MB response ceiling
  and strict allowlisted response validation.
- References are HMAC-derived and token-scoped; they are not database identifiers
  and are not accepted as mutation handles.
- The UI is intentionally read-only. It does not expose approval, reconciliation,
  retry, or provider execution controls. An operator must independently inspect
  authoritative provider evidence and use the domain-specific, authenticated
  reconciliation/approval workflow. Do not treat a lease timeout, stale timestamp,
  or error-presence flag as proof of provider absence.
- If evidence is incomplete or contradictory, stop and leave the operation in
  reconciliation-required state. Do not invent a successful/negative observation.

## Issue classes

| Issue | Triage |
|---|---|
| external_action_reconciliation_required | Compare the persisted intent with authoritative provider evidence; reconcile only through the gated action-specific workflow. |
| external_action_execution_lease_expired / external_action_execution_lease_invalid | Determine whether the provider call could have taken effect; lease expiry is not a retry authorization. |
| external_action_failed / external_action_stuck_in_progress / external_action_stale_prepared | Inspect bounded durable state and adapter evidence; distinguish definite pre-effect failure from ambiguity. |
| career_loop_failed / career_loop_stuck | Review the owner-scoped run and safe phase diagnostics; do not infer missing external effects. |
| candidate_execution_lease_expired / career_loop_malformed | Validate stored state and lease shape; malformed state requires controlled repair, not automatic resume. |

The page does not disclose raw run/operation IDs, worker owners, fencing tokens,
provider payloads, or persisted error text.
