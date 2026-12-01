# 0009 — Require an exact WSGI method for operational endpoints

## Status

Accepted

## Context

The operational WSGI adapter previously converted arbitrary `REQUEST_METHOD`
values to strings, uppercased them, and defaulted a missing value to `GET`.
That made a missing WSGI method and non-canonical values such as lowercase
`get` indistinguishable from an explicit `GET`. The candidate service already
uses a fail-closed method contract, so the operator endpoint had a weaker
transport boundary.

## Decision

The operational WSGI adapter accepts only the exact string `GET`. Missing,
non-string, empty, lowercase, non-ASCII, control-containing, and unsupported
methods receive `405 Method Not Allowed` with `Allow: GET`. The method gate
runs before route handling, authentication, and operational storage inspection.

## Consequences

- A malformed WSGI environment cannot be normalized into an authorized read.
- The public liveness endpoint remains storage-independent for an explicit `GET`.
- Authenticated issue inspection is unchanged for an explicit `GET`.
- The endpoint remains read-only; this decision adds no provider or workflow I/O.
