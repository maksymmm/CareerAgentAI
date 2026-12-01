# ADR 0112: Strict candidate application cursor segmentation

- **Status:** Accepted
- **Date:** 2026-12-01

## Context

Candidate application pagination uses an opaque cursor with four dot-delimited
components: a version marker, owner digest, collection revision, and canonical
base64url application identifier. The Python API parser rejects extra separators
because the final component must match the base64url alphabet.

The browser parser used JavaScript `split('.', 4)`. JavaScript's limit argument
silently discards later components, so a response containing a valid cursor followed
by an extra dot-delimited suffix could be accepted by the dashboard even though the
server would reject it on the next request.

## Decision

Use an unbounded separator split and require exactly four components before validating
the owner digest, revision, canonical base64url bytes, UTF-8 identifier, and page
ordering. Add a Chromium regression that supplies a valid cursor plus an extra suffix
and proves the page is discarded, no application row is rendered, and the next-page
control remains disabled.

## Consequences

The browser rejects malformed cursors at the response boundary instead of deferring
the error until another request. The API remains the authoritative validator; this is
defense in depth and does not change the cursor wire format or authorization model.
