# Decision 0087: Bound candidate API JSON nesting

## Context

The authenticated candidate API accepts bounded request bodies, but a small body can
still contain thousands of nested arrays or objects. Python's JSON decoder is recursive;
unbounded structural depth can therefore turn malformed or adversarial input into a
decoder recursion failure and an internal-server-error response before normal schema
validation.

## Decision

- Reject JSON object/array nesting deeper than 64 levels before calling `json.loads`.
- Count structural delimiters only outside quoted strings and honor backslash escapes.
- Keep the existing request byte limit and strict duplicate-member handling.
- Convert any residual decoder recursion failure into the existing invalid-JSON error.
- Reject before workflow-loop dispatch, provider resolution, or durable state mutation.

## Verification

HTTP regression coverage proves excessive nesting returns 400 and never submits a
candidate decision. A boundary test proves 64 levels remain decodable and delimiters
inside escaped strings are not treated as structure. The CI workflow independently
runs the 90% coverage CLI gate after pytest, including when pytest fails.

All test payloads are synthetic. No provider, production credential, real message,
application, or calendar action is used.
