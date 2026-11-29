# 0004 — Bind reply addresses to the persisted parent

Status: accepted

## Context

A reply's thread ID and `in_reply_to` value prove conversation membership, but
they do not prove who the reply will be sent from or to. A caller could preserve
both identifiers while replacing the recipient with an unrelated address. The
existing service and fake-provider boundaries therefore allowed a syntactically
valid reply to escape the parent conversation's address pair.

## Decision

A reply must reverse the persisted parent envelope exactly:

- reply sender equals parent recipient;
- reply recipient equals parent sender.

The communication service validates this before saving a reply draft or preparing
a durable external-action operation. The fake provider repeats the validation at
the provider boundary, which also protects the SQLite sandbox provider inherited
reply path. Retries repeat the service validation before reusing the operation.

## Consequences

Address mismatches fail before provider planning, attempt creation, or delivery.
Providers with legitimate Reply-To aliases must model a trusted normalized reply
address on the persisted parent; callers cannot supply an arbitrary override.
The invariant does not replace thread/parent ID checks or the sandbox provider's
durable parent-snapshot binding.
