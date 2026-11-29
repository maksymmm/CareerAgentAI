# ADR 0079: Candidate message draft recovery after browser and runtime restart

- Status: Accepted as a production-readiness test contract
- Date: 2026-11-28
- Scope: Candidate-approved outbound message workflow

## Context

The authenticated candidate sandbox now permits a candidate to edit the subject and
body of an unsent recruiter/employer message. The edit is persisted with a SQLite
compare-and-swap, advances the run state version, and replaces the pending approval
prompt. The existing browser test covers editing and reapproval in one runtime, but
does not yet prove that the edited draft and replacement prompt survive closing both
the browser and runtime.

A restart must not restore the old approval fingerprint or any in-memory browser
attestation. The saved draft must remain reviewable, and provider I/O must remain
blocked until the candidate explicitly approves the exact persisted replacement.

## Decision

Add a Chromium acceptance over two independent RuntimeCandidateApp instances and
fresh browser instances sharing one temporary file-backed SQLite database.

- Complete the synthetic application approval and reach the message approval gate.
- Capture the original prompt fingerprint and state version.
- Edit only the subject/body through the candidate dashboard and save through the
  authenticated PATCH /v1/candidate/runs/{run_id}/message-draft endpoint.
- Verify that the new persisted prompt advances the state version and has a different
  action fingerprint.
- Submit the old prompt directly before restart and require HTTP 409
  approval_conflict, with zero mailbox attempts or deliveries.
- Close the first browser, WSGI listener, and runtime. Start a new runtime and browser
  over the same SQLite file.
- Require the new prompt to contain the exact edited text and retain its replacement
  fingerprint; the old prompt remains rejected after restart.
- Require the candidate to explicitly approve the restored prompt before the
  communication provider is called.
- Verify one successful provider attempt, one delivery, zero replays, an outbound
  persisted message containing the edited subject/body, and a complete run.

The sandbox provider-side draft mirror is intentionally not changed by the edit route.
At the approved send boundary, the provider validates the immutable message identity
and atomically updates the mirror to the exact approved subject/body while committing
the intent, attempt and delivery evidence. An existing outbound message remains
immutable on replay.

The acceptance is deliberately no-network and uses only synthetic candidate/message
data, a temporary SQLite database, Chromium, and the SQLite sandbox mailbox. It does
not claim separate-process or power-loss durability.

## Consequences

The candidate can safely resume an edited message workflow after losing the browser
session or restarting the runtime. Persisted edits are recoverable, stale approval
cannot be replayed, and the mailbox effect remains behind a fresh explicit approval.
