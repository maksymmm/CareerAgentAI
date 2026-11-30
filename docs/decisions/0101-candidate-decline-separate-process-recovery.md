# ADR 0101: Separate-process candidate interview-decline recovery

Status: Accepted  
Date: 2026-11-29

## Context

The existing candidate decline acceptance starts two independent WSGI applications
and request-local SQLite connections in one Python process. That proves database-level
single-winner behavior, but it does not prove that the candidate workflow remains
correct when the API instances and provider objects live in separate operating-system
processes.

The critical window is a provider call that has durably claimed the operation, then
commits one calendar effect and returns an ambiguous timeout. A second process must
observe the existing durable claim, must not execute its own provider plan, and must
be able to restore and reconcile the same operation.

## Decision

Add a deterministic acceptance using two spawned Python processes, each hosting an
independent authenticated candidate WSGI application and its own SQLite/provider
objects. The processes share only the temporary file-backed SQLite database and
explicit test synchronization primitives.

The first process pauses inside the no-network SQLite sandbox provider after the
durable operation is claimed. The second process submits the same owner/event/source
version approval and must observe the committed IN_PROGRESS operation before the
first provider is released. The first provider then commits TIMEOUT_AFTER_EFFECT.

The second process restores the owner-scoped pending intent, reconciles exact PRESENT
provider evidence with explicit candidate attestation, and replays the original
approval. The test requires one provider attempt, one decline effect, zero provider
replays, one succeeded operation, and the exact source-version-plus-one declined
event.

## Safety and scope

The test uses synthetic interview data, temporary SQLite, loopback HTTP, and the
no-network SQLite sandbox calendar provider. No production credentials, live calendar
provider, real calendar mutation, application submission, or outbound message is used.

This proves process isolation for the tested timeout/recovery path. It does not claim
host/power-loss durability, filesystem fault tolerance, or behavior of a network
calendar provider.
