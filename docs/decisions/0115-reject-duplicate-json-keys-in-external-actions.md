# ADR 0115: Reject duplicate JSON keys in durable external-action records

- Status: Accepted
- Date: 2026-12-01

## Context

The SQLite external-action ledger stores intent payloads and provider results as JSON.
Python's default JSON decoder accepts duplicate object keys and silently keeps the
last value. A malformed or externally modified durable row can therefore be read as
a different operation identity or provider result than the bytes visibly contain.
That ambiguity is unsafe at the idempotency and reconciliation boundary.

## Decision

Decode every persisted operation payload and result with an
`object_pairs_hook` that rejects a repeated key at every object depth. Preserve the
existing generic malformed-operation error at the repository boundary. Do not repair,
rewrite, or delete a malformed row during a read, and do not infer a provider outcome
from it.

New writes remain unchanged: the repository serializes Python mappings, whose keys
are already unique. This is a read-integrity hardening and requires no schema
migration or provider contract change.

## Consequences

- Duplicate keys in top-level or nested intent/result objects fail closed.
- Explicit JSON null values and ordinary nested objects remain valid.
- Corrupt durable records cannot silently select a last-key-wins candidate, event,
  source version, provider identifier, or result field.
- A failed read does not mutate SQLite and never invokes or retries a provider.
- Operators must investigate malformed durable rows; the application does not
  automatically rewrite ambiguous evidence.

## Verification

Regression tests corrupt both `payload_json` and `result_json` with duplicate
keys, including nested duplicates, and require the repository to raise its generic
malformed-operation error. A positive round-trip test preserves unique nested keys
and explicit null values.
