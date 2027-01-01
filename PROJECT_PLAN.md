# CareerAgent AI Roadmap

## Current release boundary

The autonomous core and candidate sandbox backend are implemented. The candidate
dashboard now includes a persistent profile editor and a text-based resume manager.
This is not yet a public production release: real provider adapters, live candidate
job discovery, identity management, external secret management, production hosting,
and beta validation remain separate release gates.

## Phase 1 — Foundation
- [x] Git repository and GitHub source control
- [x] Architecture, database and API contracts
- [x] Candidate dashboard and approval interface
- [x] Persistent candidate profile
- [x] Persistent text-based resume manager
- [x] Docker candidate sandbox packaging
- [ ] Production identity and TLS deployment configuration

## Phase 2 — Candidate MVP
- [x] Candidate profile
- [x] Resume manager (text documents; upload/parsing remains open)
- [x] Dashboard and workflow approval/reconciliation views
- [ ] Candidate-facing live job search and saved jobs
- [ ] Employer intelligence
- [ ] Resume-to-vacancy tailoring and preview
- [ ] Email provider integration with sandbox verification

## Phase 3 — Controlled integrations
- [x] Deterministic decision engine and scheduler
- [x] Application tracker and approval gates
- [x] Sandbox communication and calendar providers
- [ ] Real application, email and calendar provider adapters
- [ ] Credential onboarding, scopes, revocation and provider contract tests
- [ ] Human-approved production action enablement

## Phase 4 — Release readiness
- [ ] Backup and restore drill
- [ ] Production observability and alerting
- [ ] Deployment automation and rollback procedure
- [ ] Security review and threat-model sign-off
- [ ] Closed beta acceptance
- [ ] Public beta

## Delivery target

Target: 31 January 2027 for a usable, documented candidate-sandbox MVP. This target
does not imply that real external providers or public production hosting are ready;
those remain explicitly gated until credentials, infrastructure, security review and
human approval are available.
