Candidate calendar action reconciliation parity (ADR 0099): the authenticated
candidate recovery inbox now accepts positive, version-bound reconciliation for
accept, decline, and reschedule actions. The service binds the exact operation type,
owner, active-action pointer, source event version/snapshot, and action fingerprint
before asking the no-network SQLite sandbox provider for evidence. Only a PRESENT
provider event matching the exact action and slot can complete the local transition;
ABSENT and UNKNOWN remain pending. HTTP/OpenAPI, SQLite restart, provider timeout-after-
effect, no-replay, owner/version/fingerprint, and Chromium dashboard regressions cover
the three action kinds. The endpoint does not execute or retry a calendar action.
Pointerless terminal-write recovery remains a separate follow-up.
Next: add bounded pointerless accept recovery and connect the decline-specific
fresh-approval/no-effect workflow to the unified recovery dashboard.

undefined