# CareerAgentAI Deployment

## Runtime contract

Production deployments must compose CareerAgentAI from environment-provided configuration. Use
`RuntimeConfig.from_env()` and reject startup when validation fails.

Required production baseline:

- `CAREER_AGENT_ENV=production`
- `CAREER_AGENT_DB_PATH` points to a durable SQLite file on persistent storage.
- `CAREER_AGENT_LOG_LEVEL` is a recognized Python logging level.
- `CAREER_AGENT_ALLOW_NETWORK_PROVIDERS` defaults to `false`; enable only when an explicitly configured provider is intended.
- `CAREER_AGENT_ALLOW_CONSEQUENTIAL_ACTIONS` defaults to `false`; enabling it does not bypass any domain human-approval gate.

Production composition must route consequential provider calls through `build_external_action_service(config, ...)`, network-backed opportunity collection through `guard_signal_provider(config, ...)`, and live job discovery through `guard_job_provider(config, ...)`. `AgentFactory.create("job_search", runtime_config=...)` applies the job-provider guard automatically and defaults to a validated, network-disabled configuration when one is not supplied. These wrappers consume the validated runtime flags at the execution boundary, so the default `false` values are effective kill switches rather than documentation-only settings. Direct construction of unguarded real-provider execution paths is not a supported production composition.

Secrets and provider credentials must come from the deployment secret store or process environment. Do not put credentials in repository files, images, logs, migration SQL, or test fixtures.

## Database

Back up the SQLite database before every release that introduces schema changes. Versioned migrations are applied through `SQLiteMigrationRunner`. Applied migrations are stored in `schema_migrations` with a SHA-256 checksum.

Never edit an already-applied migration. A checksum mismatch is a deployment failure and must be investigated rather than bypassed. Migrations marked `destructive=True` require explicit `allow_destructive=True`; treat that flag as a human change-control gate and take a verified backup first.

Use one durable database path per environment. Do not use `:memory:` in production.

SQLite connections explicitly enable URI filenames. The worker and renewal
connections use the same URI semantics. External-action lease/fencing coordination is
single-host only; do not point multiple application hosts at the same SQLite database
and assume it provides distributed ownership. URI paths and query keys/values are
case-sensitive: `mode=memory` selects memory, while `MODE=MEMORY` is ignored by
SQLite and leaves a file-backed database eligible for heartbeat renewal. URI
percent-encoding is decoded and repeated query keys use the last value.
Deployments that previously relied on a literal filename beginning with `file:`
must move that database to an ordinary filesystem path before adopting this release;
URI-looking paths now have explicit URI meaning.

Production configuration classifies URI databases from SQLite's case-sensitive,
percent-decoded path and last-value-wins `mode` and `vfs` semantics, rejecting encoded
or fragment-bearing memory URIs and the ephemeral `vfs=memdb` backend. URI text is
preserved unchanged for worker connections.
Configuration validation never opens or creates the URI target. Unsupported `mode`
values fail validation, while empty and `:memory:` URI paths remain classified as
ephemeral regardless of an explicit non-memory mode. Actual accessibility is checked
when a component opens its required connection.
Raw and percent-encoded NUL bytes are rejected before SQLite opens the URI, so
configuration text cannot be silently truncated to a different database filename.

## Caller ownership

Existing autonomous-loop entry points require the authenticated caller's `user_id`,
including approvals, recovery, readback and all three reconciliation resolvers.
Pass it from trusted authentication/session context; do not copy it from a client
payload or from the run being loaded. Cross-user and missing run identifiers have
the same error response. This is a deliberate API tightening: callers must supply
the identity explicitly; there is no legacy identity-free fallback.

## Observability

Configure JSON logs with `configure_structured_logging()`. Wrap request/run entry points in `correlation_scope()` and pass stable correlation identifiers when available. Put structured data in `log_event(..., **fields)`; credential-like field names are redacted.

`SQLiteOperationalProbe` detects failed or reconciliation-required external actions, stale prepared operations, expired or malformed external-action leases (lease state and expiry only in the public API; owner/fence values remain internal), legacy stale in-progress operations, failed autonomous loops, and non-human-gated loops that have stopped progressing.

The read-only operational WSGI API provides:

- `GET /healthz` — liveness only.
- `GET /v1/operational/issues?stale_after_seconds=...&limit=...` — authenticated operational issues (default `limit=100`, maximum `500`; always inspect `truncated` before treating a page as exhaustive).


The issue feed uses stable HMAC-derived opaque references scoped to the operational bearer token and a strict allowlist of public fields. It does not expose raw run/operation IDs, worker owners, fencing tokens, provider payloads or persisted error text. Required status-specific SQLite indexes are created by the durable repositories; if they are missing, inspection fails closed with a sanitized error rather than performing an unbounded scan.

The issues endpoint requires a bearer token supplied at composition time. Serve the WSGI app behind TLS and do not expose the token in command-line arguments or logs. The OpenAPI 3.1 document is generated by `openapi_document()`.

Use `build_operational_app_from_env()` as the operational API composition root and set
`CAREER_AGENT_OPERATIONAL_BEARER_TOKEN` through the deployment secret store. The token
must contain 32 to 4096 ASCII characters. Database-backed requests open and close an
isolated read-only SQLite connection within their execution context; a missing database
is never recreated by the inspection endpoint. Liveness remains available
when SQLite cannot be opened, while inspection returns a sanitized JSON error. Register
the application's idempotent `close()` with the process shutdown hook to reject later requests.
Invalid token input fails before runtime validation can probe or create a SQLite URI.

## Candidate sandbox service

The deployable candidate approval sandbox starts with:

```bash
python -m career_agent_ai.application.runtime.candidate_service
```

In addition to the safe runtime baseline, configure:

- `CAREER_AGENT_CANDIDATE_SANDBOX=true`
- `CAREER_AGENT_CANDIDATE_ID_CUTOVER=drain-and-replace-scoped-v2`
- `CAREER_AGENT_CANDIDATE_HOST` as an explicit IPv4/IPv6 address (default `127.0.0.1`)
- `CAREER_AGENT_CANDIDATE_PORT` (default `8080`)
- `CAREER_AGENT_CANDIDATE_BEARER_TOKEN` from the secret store, 32–4096 ASCII characters
- `CAREER_AGENT_CANDIDATE_USER_ID` as the authenticated owner identity

Keep `CAREER_AGENT_ALLOW_NETWORK_PROVIDERS=false` and
`CAREER_AGENT_ALLOW_CONSEQUENTIAL_ACTIONS=false`. This entrypoint deliberately composes
only fake no-I/O providers. Put TLS and multi-user identity resolution in a trusted
reverse proxy/authentication layer before exposing it beyond a single candidate. SIGTERM
performs graceful listener/runtime cleanup; failed validation or listener binding aborts
startup.

Configure the orchestrator to use `GET /healthz` for liveness and `GET /readyz` for
readiness. Both probe routes are intentionally unauthenticated and return minimal,
non-cached JSON. Readiness verifies that the already-created durable SQLite database can
be opened read-only; a missing or unavailable database returns `503` without creating a
new file or exposing its path. Do not route candidate workflow traffic to an instance
until readiness returns `200`.

### Container runtime

Build the candidate image from the repository root and run it with an immutable root
filesystem. Mount only the SQLite data directory writable and inject candidate identity
and bearer credentials through the deployment secret/configuration mechanism:

```bash
docker build --tag careeragentai:candidate .
docker run --read-only \
  --tmpfs /tmp:rw,noexec,nosuid,size=16m \
  --mount type=volume,src=careeragent-data,dst=/var/lib/careeragent \
  --publish 127.0.0.1:8080:8080 \
  --env CAREER_AGENT_CANDIDATE_BEARER_TOKEN \
  --env CAREER_AGENT_CANDIDATE_USER_ID \
  careeragentai:candidate
```

The image runs as numeric UID/GID `10001:10001`. Keep the published listener behind the
trusted TLS/authentication proxy, make `/var/lib/careeragent` a backed-up persistent
volume, and do not mount source code or the container root writable. Network-provider
and consequential-action kill switches are fixed to safe defaults in the image and must
remain false for the sandbox release. The base image is pinned by immutable digest;
update that digest only through a reviewed dependency change. The entrypoint applies
`umask 077`, so the data directory remains owner-only and newly created SQLite files are
not readable by other container identities.

### Docker Compose sandbox deployment

The repository includes a hardened single-candidate Compose definition in
`compose.yaml`. It builds the pinned candidate image, keeps the published listener
on host loopback, uses a persistent named volume, and retains the image's healthcheck.
The container has a read-only root filesystem, a bounded no-exec temporary filesystem,
all Linux capabilities dropped, and `no-new-privileges`. Network-backed providers
and consequential actions are explicitly disabled.

Export the two required values in the shell or inject them through your secret manager;
do not commit them to an env file:

```bash
export CAREER_AGENT_CANDIDATE_BEARER_TOKEN='replace-with-a-secret-of-at-least-32-ascii-characters'
export CAREER_AGENT_CANDIDATE_USER_ID='your-candidate-owner-id'
docker compose config --quiet
docker compose up --build -d
docker compose ps
```

The service is reachable only through `http://127.0.0.1:8080` by default. Compose
overrides the image liveness probe with the bounded `/readyz` probe, so the container
is healthy only after the mounted SQLite database passes its integrity and schema
checks. Set `CAREER_AGENT_PUBLISHED_PORT` to change the host port without changing the
container listener. Put a separately managed TLS/authentication proxy in front before
remote access; this Compose file does not create a public ingress, TLS termination,
multi-user identity provider, production provider credentials, or a hosted deployment. Back up
the `careeragent-data` volume before upgrades. `docker compose down` preserves it;
do not use `docker compose down -v` unless deletion of all candidate data is explicitly
approved.

## Release procedure

The trusted integration workflow emits `candidate-release-manifest.json`. It binds the
reviewed source commit, local Docker image/config ID, and SHA-256 of the exact SBOM,
vulnerability report and identity evidence. Consumers must parse the canonical versioned
document strictly and recompute every evidence checksum. Its publication status is
deliberately `unpublished`: the local image ID is not an OCI registry manifest digest
and must never be converted into a `repository@sha256:...` deployment reference.

The current workflow does not publish the image to a registry. Registry publication,
signed provenance and environment promotion remain a separate release step; never
substitute either a mutable tag or this local image ID for a published manifest digest.

1. Run the complete repository test command with coverage >=90%.
2. Review the release diff for credentials, provider endpoints, migrations, and permission changes.
3. Back up the production database.
4. Validate production environment configuration before starting workers.
5. Apply pending non-destructive migrations.
6. Start one instance and verify `/healthz`, candidate `/readyz`, structured logs, and the operational issue endpoint.
7. Enable additional workers only after the initial instance is healthy.
8. Keep consequential actions disabled until the configured real providers and human-approval workflow have been verified.
9. If a migration or startup check fails, stop deployment. Restore from backup when necessary rather than editing migration history.

## Rollback

Code may be rolled back only when its database expectations remain compatible with the migrated schema. Schema rollback is not automatic. Prefer forward fixes; for destructive recovery, use a verified backup and explicit human change control.
