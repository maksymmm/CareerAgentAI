Relevance boundary follow-up: hyphens are separators between complete technology
identifiers and location tokens, while letters, digits, underscore, plus, hash and
period remain part of identifier boundaries. Java matches Java-based and New matches
New-York, but Java still does not match JavaScript-based. Parameterized title/description
and location regressions cover both positive and negative cases. Exact-head CI and
Codex review are required before the relevance PR can merge.

Candidate relevance false-positive and salary integrity regression:
keyword/title/description matching now uses true Unicode-aware token boundaries
without treating the literal letter "w" as a word-class escape. This prevents Java
from matching JavaScript, Python from matching Pythonista, and city prefixes from
receiving partial location credit, while preserving identifiers such as C++, C#,
.NET and Node.js. Non-finite and malformed salary bounds remain unknown. Focused
regressions cover negative and positive boundary cases. Exact-head CI and Codex review
are required before the existing relevance PR can merge.

# Autonomous Implementation Plan

Provider-evidence-verified application, message, and interview reconciliation (ADR 0001/0002/0003): positive claims require matching durable ledger evidence; negative claims require explicit confirmed absence; malformed evidence and lookups inside an existing SQLite transaction fail closed. Candidate submission, mailbox, and calendar providers now persist exactly-once sandbox effects across restart without network access or real-world actions. Next: exact-head CI/review, then audit all three evidence paths for concurrent writer contention and operator-facing recovery observability.

Durable sandbox application provider: the candidate sandbox replaces the per-request in-memory
submission fake with a SQLite-ledger provider whose outcomes (success, no effect, retryable no
effect, interruption before effect, timeout after effect, evidence mismatch) are scripted by an
injected plan. Regressions cover exactly-once provider effects across restart and reconciliation,
concurrent same-key submissions, collision-safe durable key/intent conflicts even after a no-effect restart,
definitive no-effect followed by a same-intent approved attempt, and the production-composition
HTTP path with owner, token and state-version rejection. Reconciliation verifies the provider ID
and complete intent against durable evidence. No endpoint or OpenAPI change. Next: exact-head
CI/review, then extend evidence verification to interview reconciliation.

Candidate application no-effect restart acceptance: production sandbox composition now
forces the first fake submission into an ambiguous outcome, restarts against the same SQLite
database, posts a version-bound `submitted=false` observation through HTTP and proves exactly
one safe retry reuses the original operation ID. The durable operation finishes succeeded and
no real application, credential or network provider is used.
Next: exact-head CI/review, then extend restart acceptance to message/calendar no-effect paths.

Candidate no-effect reconciliation acceptance: browser regressions now exercise the explicit
no-delivery and no-calendar-effect controls after version-bound verification attestation. The
production HTTP boundary receives `delivered=false` and `completed=false` without invented
provider evidence, then disables both outcome controls until a fresh status read. The test uses
only the injected sandbox loop and performs no real message or calendar action.
Next: exact-head CI/review, then add application no-effect retry acceptance through SQLite.

Candidate reconciliation verification attestation: after a fresh application, message or
interview reconciliation snapshot, both outcome buttons remain disabled until the candidate
explicitly attests that the provider result was independently verified for the displayed run
version. Attestation is gate-specific and is cleared and disabled after every attempt or any
version, run, token or session invalidation. Static contract checks and Chromium coverage span
all three gates without contacting a real provider.
Next: exact-head CI/review, then exercise negative/no-effect retry acceptance end to end.

Candidate reconciliation strict progress: application, message and interview
reconciliation responses are accepted only after they move beyond the corresponding
reconciliation gate. A response that remains ambiguous at the same gate or returns to
the provider-action phase can no longer be displayed as completed reconciliation; the UI
fails closed and requires a fresh status read. Gate-scoped static contract assertions
cover both non-progress phases for every action without excluding legitimate later phases,
and Chromium intercepts a same-gate application response.
Next: exact-head CI/review, then continue reconciliation recovery hardening.

Candidate reconciliation response monotonicity: application, message and interview
reconciliation responses are accepted only within the forward state-machine suffix for
that action. A syntactically valid rollback phase can no longer be presented as a completed
provider observation; the UI fails closed, disables evidence controls and requires fresh
status. Shared validation, static contract assertions and a Chromium regression cover an
intercepted rollback without invoking the provider resolver.
Next: exact-head CI/review, then continue reconciliation recovery hardening.

Candidate read-only error continuity: sanitized backend failures and rejected malformed
responses from independent run, application, history and event browsing preserve the
already verified run overview. The shared guarded error renderer now receives an explicit
read-only policy from each collection/detail trigger; workflow-changing requests keep the
default fail-closed clearing behavior. Static and Chromium regressions cover the policy
boundary and an authenticated application-list failure.
Next: exact-head CI/review, then continue candidate workflow recovery hardening.

Candidate read-only overview continuity: after a verified owner-scoped status refresh,
independent run, application, history and event browsing preserves the visible run phase,
version and durable ID. Status-changing, consequential and context-changing operations
still clear it, so reconciliation evidence remains visible without weakening stale-state
invalidation. Static and Chromium regressions cover both the request classification and
the end-to-end application browsing path.
Next: exact-head CI/review, then continue candidate workflow recovery hardening.

Interview reconciliation candidate workflow: an authenticated owner-scoped POST route accepts
only a strict completed/no-effect observation bound to the displayed durable state version.
Completed actions require validated provider event evidence; no-effect observations forbid it.
Candidate sandbox controls require a fresh owned reconciliation snapshot, clear evidence whenever
the version or run/token/session context changes, and fail closed after any attempt. Production
runtime delegation uses request-local SQLite with guaranteed cleanup; OpenAPI, request, runtime,
static, and browser regressions prevent contract drift or test-only wiring. Next: exact-head
CI/review, then audit complete reconciliation parity for remaining workflow gaps.

Message reconciliation candidate workflow: an authenticated owner-scoped POST route accepts
only a strict delivered/no-effect observation bound to the displayed durable state version.
The production request adapter opens and closes SQLite per request. Candidate sandbox controls
are enabled only by a fresh owned message-reconciliation snapshot and are invalidated after
submission, conflicts, uncertain responses, or any run/token/session context change. Runtime,
OpenAPI, static and browser regressions prevent test-only wiring or contract drift. Next:
exact-head CI/review, then interview reconciliation HTTP/UI parity.

Candidate application reconciliation UI: the sandbox enables explicit submitted/no-effect
controls only from a fresh owner-scoped reconciliation status snapshot and binds the POST
to that snapshot's durable version. Provider evidence is cleared when that observed version
advances, so evidence from one ambiguity cannot resolve a later retry. Confirmed success requires a validated provider ID;
every success, conflict or uncertain result disables the controls until status is refreshed.
A browser regression covers production HTTP wiring, invalid evidence and the exact versioned
request. Next: exact-head CI/review, then message reconciliation HTTP/UI parity.

Application reconciliation HTTP workflow: an authenticated owner-scoped POST route
accepts only a strict versioned provider observation and delegates to the durable
application resolver. Confirmed success requires a provider submission identifier;
confirmed non-submission forbids one. The decision is bound to the observed state
version, so a lost-response replay cannot resolve a newer ambiguity or call the
provider again. OpenAPI, request-validation and SQLite replay regressions are included.
Completed by the candidate reconciliation UI entry above.

Message/interview reconciliation replay hardening: both provider-outcome resolvers
accept an optional observed durable state version and reject invalid or stale versions
before lease acquisition, durable mutation or provider retry. SQLite regressions create
a second ambiguity and prove replaying the first negative observation cannot issue a
third message or calendar provider call.
Next: exact-head CI/review, then expose only snapshot-bound reconciliation contracts.

Candidate live-readiness integrity: `/readyz` now performs a deadline-bounded SQLite
`quick_check(1)` on every probe, in addition to startup validation and schema checks.
Late storage corruption therefore removes the candidate service from readiness before
new authenticated workflow traffic is accepted, while the read-only connection is
always closed and the response remains fail-closed and non-disclosing. A SQLite
progress handler interrupts scans that exceed the listener-safe execution budget.
Readiness also rejects a successful result that completes after the deadline when
SQLite performs slow page reads without invoking the VM progress callback.
Next: exact-head CI/review, then continue candidate provider reconciliation hardening.

Candidate CI dependency resilience: the full browser gate now retries Playwright's
system dependency installation three times with bounded backoff. Transient Ubuntu
archive DNS failures no longer discard an otherwise review-ready candidate workflow
change, while the third failure still exits closed before tests or merge. A workflow
contract regression preserves the retry and terminal failure semantics.
Next: exact-head CI/review, then continue candidate provider integration hardening.

Candidate HTTP restart acceptance: a real sandbox composition now exercises the
published start, status, prompt and approval routes across two runtime restarts. SQLite
must retain the owner-scoped run, the fake provider submission must complete once, and
a replayed approval must fail without adding a second external-action operation. No
network provider, production credential, calendar, message or real application is used.
Next: exact-head CI/review, then continue candidate workflow recovery hardening.

Candidate release base refresh: the immutable runtime base advances from Python
3.12.15 to the official Python 3.12.16 slim-bookworm index digest after the trusted
integration Grype database began reporting a fixed critical vulnerability. The scanner
policy remains fail-closed with no ignore rule or lowered severity; exact integration
CI must rebuild, rescan and emit the complete release evidence bundle.
Next: exact-head CI/review, then verify integration release evidence.

Candidate status browser synchronization: intercepted malformed status responses now
wait for the actual owner-scoped `/status` response before removing the Playwright
route. Repeated invalid-state scenarios can no longer match stale result text and race
an in-flight `route.fetch()`/`route.fulfill()`, keeping the full CI coverage gate
deterministic without weakening candidate response validation.
Next: exact-head CI/review, then continue candidate workflow recovery hardening.

Candidate workflow method integrity: missing, non-string, empty, non-ASCII,
non-alphabetic and non-uppercase WSGI methods fail before authentication, storage or
workflow access. Canonical unsupported verbs retain route-specific `Allow` responses,
preventing a global method guard from weakening the documented HTTP contract. Fifty-
three focused regressions cover every candidate workflow route and the existing status
method boundary.
Next: exact-head CI/review, then continue candidate workflow recovery hardening.

Candidate ranking snapshot integrity: normalized job ID, title, company and optional
company ID are captured before adaptive ranking. Any mutation of selected or non-selected
candidate objects fails before state persistence, approval or submission, and durable
state is populated only from the validated snapshot. End-to-end regressions cover each
persisted field and a non-selected candidate.
Next: exact-head CI/review, then continue candidate/provider workflow acceptance.

Candidate ranker result-set integrity: the adaptive ranker must return one unique,
score-ordered selection for every validated provider job in an immutable tuple. Missing,
duplicate, injected or malformed tail results now fail before state mutation, approval
or submission; regressions cover container, completeness, membership, ordering and
non-selected metadata.
Next: exact-head CI/review, then continue candidate/provider workflow acceptance.

Candidate ranker metadata integrity: relevance, adjustment, total score, evidence count
and decision reason are now validated together before durable state mutation. Malformed,
non-finite, inconsistent, negative or unbounded ranker output fails before application
creation, approval or submission. Parameterized end-to-end regressions cover every field.
Next: exact-head CI/review, then continue candidate/provider workflow acceptance.

Candidate ranking selection integrity: the adaptive ranker may select only an object
from the validated and deduplicated provider set. Injected or stale ranker output now
fails before durable application creation or approval. An end-to-end regression proves
no application and no submission are produced.
Next: exact-head CI/review, then continue candidate/provider workflow acceptance.

Candidate provider identity deduplication: stable job IDs are accepted once before
adaptive ranking, preventing repeated upstream records from multiplying ranking inputs
or durable draft candidates. An end-to-end regression proves the first valid record
wins and the workflow still stops at human approval without submission.
Next: exact-head CI/review, then continue candidate/provider workflow acceptance.

Candidate discovery page-size continuity: pagination metadata is trusted only when its
declared page size does not exceed the 20 records requested by the workflow. A larger
declaration now uses bounded full-page inference, allowing a valid second-page vacancy
to reach approval without permitting unbounded traversal or external submission.
Next: exact-head CI/review, then continue candidate/provider workflow acceptance.

Candidate discovery page bounds: the workflow now rejects a provider page containing
more than the requested 20 records before ranking or durable application preparation.
An end-to-end regression proves an oversized otherwise-valid page creates no approval,
application or submission, preserving bounded work at the provider boundary.
Next: exact-head CI/review, then continue candidate/provider workflow acceptance.

Candidate probe cache isolation: liveness/readiness success, sanitized failure and
method-rejection responses now emit both modern `Cache-Control: no-store` and legacy
`Pragma: no-cache` directives from one shared policy. Four regressions cover both
probe routes across body responses and empty `405` rejection responses.
Next: exact-head CI/review, then continue candidate service boundary hardening.

Candidate probe method integrity: public liveness/readiness routes now require an
explicit exact `GET` instead of defaulting a missing WSGI method to an authorized
probe read. Missing, empty, differently cased, non-string and unsupported methods fail
with `405` before readiness can open storage. Fourteen regressions cover both routes.
Next: exact-head CI/review, then continue candidate service boundary hardening.

Candidate readiness schema completeness: startup and `/readyz` now require every
durable career-loop column used by ownership, phase projection, optimistic versioning
and execution claims. A partially migrated table fails closed instead of advertising
readiness and failing later during an authenticated workflow. Nine SQLite regressions
cover each missing column and the complete compatible schema.
Next: exact-head CI/review, then continue candidate workflow readiness.

Arbeitnow transfer-framing integrity: any declared `Transfer-Encoding` now aborts the
sandbox response before its body is read. This keeps urllib's decoded transfer framing
from making the configured byte ceiling or `Content-Length` contract ambiguous.
Regressions cover chunked/identity/combined, non-string, empty and duplicate values.
Next: exact-head CI/review, then continue provider response integrity coverage.

Arbeitnow declared/body length integrity: a valid bounded `Content-Length` must equal
the actual bytes returned by the transport. Understated and overstated bodies now fail
before JSON decoding instead of being accepted as a different response representation.
Sandbox regressions cover both mismatch directions and response closure.
Next: exact-head CI/review, then continue provider response integrity coverage.

Arbeitnow request-query integrity: trusted-origin redirects and final response URLs
must preserve the exact requested page/search query. Same-host page substitution,
parameter injection and reordering are rejected before following or reading a body.
Sandbox regressions cover redirect preflight, final-response rejection and compatible
authority/path normalization.
Next: exact-head CI/review, then continue provider result integrity coverage.

Candidate status failure fail-closed: an unsuccessful or invalid authenticated status
refresh now retires any locally loaded approval prompt, clears its details and disables
both decisions until a current prompt is loaded again. Chromium covers a private backend
failure without leaking its text or preserving stale action controls.
The invalidation is guarded by input context rather than unrelated result-pane ordering,
so an overlapping read-only collection request cannot preserve the stale prompt.
Next: exact-head CI/review, then continue candidate/provider workflow readiness.

Candidate application approval semantics: job/application identities and visible text must be
normalized and non-empty, optional company identity remains nullable, and Web Crypto must prove
the lowercase SHA-256 digest matches the exact UTF-8 artifact before rendering. Chromium rejects
a syntactically valid mismatched digest without disclosure or decision activation, then proves the
next valid nullable-company application remains actionable.
Next: exact-head CI/review, then continue candidate/provider workflow acceptance.

Candidate message approval semantics: provider message details now require provider-safe message,
sender and recipient identifiers, a normalized non-empty header-safe subject, and a normalized
non-empty body before rendering. Chromium rejects a path-like message ID and injected subject
without disclosure or decision activation, then proves the next valid message remains actionable.
Next: exact-head CI/review, then continue candidate/provider workflow acceptance.

Candidate interview approval semantics: provider schedule details now require a valid event ID,
closed event type, actionable proposed/reschedule status, real calendar date, exact local time and
UTC-offset formats, and a browser-recognized IANA timezone before rendering. Optional end fields
must be wholly absent or wholly valid. Chromium rejects an impossible provider date/status without
disclosure or decision activation, then proves the next valid nullable interview remains actionable.
Next: exact-head CI/review, then continue candidate/provider workflow acceptance.

Candidate approval-text boundary: prompt titles and every candidate-visible text detail now
retain their domain length ceilings and reject forbidden controls or malformed Unicode before
rendering. Application prompts additionally require the expected pre-submission `saved` status.
Chromium rejects an oversized provider company value, then proves nullable application and
interview prompts remain actionable.
Next: exact-head CI/review, then continue candidate/provider workflow acceptance.

Candidate approval-detail value boundary: exact field names are no longer sufficient;
message/interview details must contain only string values, while application versions and
artifact digests retain their bounded integer and lowercase SHA-256 contracts. Chromium
proves a structured private payload hidden inside an allowed field is rejected without
rendering or activating a decision. It then proves the existing nullable application
company ID and nullable interview end fields remain valid and actionable.
Next: exact-head CI/review, then continue candidate/provider workflow acceptance.

Candidate approval-detail boundary: the sandbox now accepts only the exact public detail
field set for application, message and interview prompts. Extra provider or internal fields
invalidate the prompt before rendering and before approve/decline controls activate. A
Chromium regression proves a contaminated prompt cannot disclose its private field and that
a subsequent valid prompt remains actionable.
Next: exact-head CI/review, then continue candidate/provider workflow acceptance.

Candidate ranking text integrity: provider descriptions and location country/city
values now pass bounded control-character and Unicode-surrogate validation before
deterministic ranking, while location remote flags must be actual booleans. Malformed
records are skipped without hiding a valid peer or crossing the application approval
boundary. End-to-end regressions cover every rejected scalar and no submission.
Next: exact-head CI/review, then continue candidate/provider workflow acceptance.

Candidate ranking boundary now rejects non-text provider title, description, company
name and location scalars before the scorer can stringify or interpret them. A malformed
record cannot fail the run or leak an object representation when a valid job remains.
Five end-to-end regressions retain the approval/no-submission boundary.
Next: exact-head CI/review, then continue candidate/provider workflow acceptance.

Candidate discovery now validates bounded title/company text before ranking and
page selection. Unpersistable provider records are skipped, allowing a valid peer
or later page to reach the durable approval boundary. Eight regressions cover NUL
and surrogate text in both fields, same/next-page selection, restart and no submission.
Next: exact-head CI/review, then continue candidate/provider workflow acceptance.

Candidate optional company identity: malformed provider-owned company IDs now degrade
to the existing empty aggregate identity instead of failing an otherwise valid run.
The human approval still exposes the bounded company name, while the durable draft
stays valid and no submission occurs. An end-to-end regression covers an oversized
external ID through discovery, application preparation and the approval boundary.
Next: exact-head CI/review, then continue complete candidate workflow hardening.

Candidate adaptive-attribute bounds: normalized learning terms now discard individual
tokens that exceed the durable `JobApplication.job_skills` limit. A valid request can
therefore include a long uninterrupted keyword token without failing application
preparation or bypassing the approval boundary. Unit and end-to-end loop regressions
cover bounded skill persistence and prove that no external submission occurs.
Next: exact-head CI/review, then continue complete candidate workflow hardening.

Arbeitnow pagination continuity: every non-null `links.next` must remain on the exact
trusted API origin/path and carry one canonical page number matching the next page the
provider will request. Foreign, repeated, skipped and duplicate page declarations now
abort discovery instead of silently driving an unrelated continuation. Sandbox
regressions cover trusted two-page discovery and malformed continuation metadata.
Next: exact-head CI/review, then continue provider result integrity coverage.

Arbeitnow cross-page deduplication: normalized vacancies are accepted at most once
per search by stable internal job ID, even when the upstream API repeats a record on
the same or a later page. The first valid matching record wins, preserving order and
preventing duplicate ranking/decision inputs. A two-page sandbox regression proves
the duplicate is suppressed while a distinct vacancy remains discoverable.
Next: exact-head CI/review, then continue provider result integrity coverage.

Arbeitnow numeric salary contract: structured salary values accept only finite,
non-negative numbers with minimum not exceeding maximum. NaN, infinity, negative and
reversed ranges no longer abort discovery or create corrupt ranking inputs; the valid
vacancy remains available without salary metadata. Sandbox regressions cover numeric
and string edge cases plus valid ranges and one-sided values.
Next: exact-head CI/review, then continue provider result integrity coverage.

Arbeitnow job-link safety: provider payload links now reach the internal job model
only when they are absolute HTTP(S) URLs without control characters, malformed ports
or embedded credentials. Unsafe links are dropped while the otherwise valid vacancy
and its stable slug identity remain discoverable. Sandbox regressions cover active
content schemes, scheme-relative URLs, credentials, invalid ports and valid links.
Next: exact-head CI/review, then continue provider failure coverage.

Arbeitnow response encoding contract: sandbox transports reject compressed or
otherwise encoded HTTP bodies before reading them, so the configured byte ceiling
cannot be bypassed by decompression and JSON parsing never depends on implicit
transport behavior. Missing or explicit identity encoding remains compatible.
Next: exact-head CI/review, then continue provider failure coverage.

Candidate workflow request exclusion: approval-prompt loading now refuses to overlap
status refresh or recovery, while status refresh refuses to overlap a pending prompt.
Static regression contracts verify every guard precedes its authenticated fetch and
that prompt controls remain disabled until all competing workflow requests settle.
Next: exact-head CI/review, then continue candidate/provider workflow readiness.

Candidate approval prompt request deduplication: prompt invalidation now retires stale
content without releasing the independent in-flight lock. A run or token change cannot
start a replacement authenticated prompt read until the original settles; the controls
then recover without exposing the stale prompt. Chromium covers delayed response,
context invalidation and repeated programmatic activation.
Next: exact-head CI/review, then continue candidate workflow readiness.

Candidate status request deduplication: the sandbox disables its refresh control and
marks the inspect panel busy while the authenticated status read is unresolved.
Repeated pointer or programmatic activation cannot launch an overlapping read, and
success or failure restores the control. Chromium covers the delayed response and
duplicate activation without enabling external actions.
Next: exact-head CI/review, then continue candidate workflow readiness.

Candidate start request deduplication: the sandbox disables its start control and
marks the start panel busy while the current authenticated POST is unresolved.
Repeated pointer or programmatic activation cannot launch a second start; completion
and failure restore the control, while input invalidation retires the stale response
so it cannot select a run after the token or any submitted run ID, keyword, location,
or profile changes. Chromium covers delayed starts, duplicate activation, token
invalidation, and every editable start field without enabling external actions.
Next: exact-head CI/review, then continue candidate workflow readiness.

Owner projection restart hardening: writable loop storage now resumes the
`owner_user_id` payload projection for every valid row still left NULL, even when a
previous process persisted the schema change before completing its backfill. A
restart regression proves owner-scoped discovery and subsequent optimistic saves
recover instead of hiding or permanently conflicting on the legacy run.
Next: exact-head CI and Codex review, then continue candidate workflow readiness.

Arbeitnow response media contract: when sandbox transports declare `Content-Type`,
accept only an unambiguous `application/json` declaration with an optional UTF-8
charset. Reject non-JSON media, unsupported parameters, non-ASCII/non-string values
and conflicting duplicates before reading any body. Missing declarations remain
compatible with existing minimal transports, while bounded reads and strict JSON
decoding remain authoritative.
Next: verify exact-head CI and Codex review; continue provider failure coverage.

Candidate run phase filtering: writable loop storage maintains a migrated phase
projection and owner/phase/run-ID index on every optimistic save. The authenticated
runtime and HTTP collection accept only `CareerLoopPhase` values and preserve run-ID
keyset pagination. The sandbox selector carries the phase across pages, clears stale
rows on change, and rejects responses outside the selected phase. Restart, ownership,
migration, query-plan, API and Chromium regressions cover the read-only contract.
Next: exact-head CI and Codex review, then continue candidate workflow readiness.

Candidate schedule status filtering: the authenticated schedule collection and
runtime accept an optional domain-validated lifecycle status, apply it inside the
owner-scoped SQL query, and preserve event-ID keyset pagination. A composite
candidate/status/event index supports the filtered path, and the read-only dashboard
keeps the selected status across pages without enabling calendar actions.
Next: exact-head CI and Codex review, then continue candidate workflow readiness.

Candidate application status filtering: the authenticated tracker API and runtime
accept an optional domain-validated lifecycle status, filter inside the owner-scoped
read-only SQL query, and preserve ID-keyset pagination through a dedicated composite
index. The sandbox selector carries the filter across pages and clears stale pages on
change. Storage, HTTP, OpenAPI, restart, pagination and Chromium regressions cover the
contract without enabling application actions.
Next: verify exact-head CI and Codex review; continue candidate workflow readiness.

Arbeitnow declared-size guard: validate every `Content-Length` occurrence as strict
ASCII digits, reject conflicting duplicates, and reject declared oversized responses
before reading their body. The existing
bounded read remains authoritative when the header is absent or understates the body.
Sandbox regressions prove invalid/oversized bodies are never read and valid declared
sizes remain compatible.
Next: verify exact-head CI and Codex review; continue provider failure coverage.

Arbeitnow explicit-status contract: sandbox transports must provide an exact integer
HTTP status; a missing attribute no longer defaults to a successful 200 response.
Regression coverage proves rejection before body reads and gives every byte-stream
fixture an explicit status.
Next: verify exact-head CI and Codex review; continue provider failure coverage.

Arbeitnow strict JSON contract: decoded pages reject duplicate object members,
non-standard NaN/infinity constants and excessive nesting instead of accepting
ambiguous or Python-specific payloads. All failures surface as the same deterministic
invalid-JSON provider error and close the response before any page is accepted.
Next: verify full CI and Codex review; continue provider failure coverage.

Arbeitnow transport contract: each sandbox response must expose an exact integer HTTP
status in the protocol range and return bytes from its bounded read. Boolean, string,
float, missing/out-of-range statuses and non-byte bodies now fail with deterministic
provider errors before decode or partial result acceptance. Responses close on every
rejection. Next: verify full CI and Codex review; continue provider failure coverage.

Arbeitnow configuration contract: timeout must be a finite positive numeric value,
while page and response limits must be positive integers. Booleans, NaN/infinity,
strings and missing values now fail deterministically during construction instead of
reaching transport or pagination with ambiguous runtime errors. Sandbox tests cover
every rejected category and integer-timeout normalization before transport.
Next: verify full CI and Codex review; continue provider sandbox failure coverage.

Arbeitnow page-envelope failure atomicity: every decoded page requires list-valued
data and a valid optional links/next contract. A malformed first or later page aborts
the whole search instead of returning a plausible but incomplete prefix. Sandbox
tests cover invalid data, links and next types plus explicit retry from page one.
Next: verify full CI and Codex review; continue provider sandbox failure coverage.

Arbeitnow redirect trust: the active discovery adapter validates every redirect
destination before urllib follows it, then validates the final URL again before
reading the response. Scheme downgrades, foreign or deceptive hosts, credentials,
non-default ports, alternate paths and fragments therefore cannot receive a follow-up
request. Exact authority/path spelling also rejects empty or zero-padded ports and
repeated trailing slashes. Sandbox tests cover trusted HTTPS variants and fail-closed
preflight/final-response cases without making external requests.

Arbeitnow response bounding: the active job-discovery adapter now limits every
HTTP page before decoding (2,000,000 bytes by default, positive integer override).
Overflow closes the response and aborts pagination without returning partial results.
Sandbox transport tests cover the exact UTF-8 byte boundary, oversized bodies before
JSON parsing, a later-page failure and explicit retry from page one.
Next: verify full CI and Codex review; continue provider sandbox failure coverage.

Contextual private-request errors: application detail, application history, event
detail and approval-prompt failures now expose distinct operation-specific generic
messages. Backend and malformed-JSON payloads remain suppressed. Chromium regressions
verify accurate recovery guidance without leaking private response text.
Next: exact-head CI/review, then continue bounded dashboard usability.

Candidate detail request deduplication: application/event detail triggers and the
application-history control are disabled for their current read-only request. Repeated
activation cannot start a second request; success and failure restore retry controls,
while selection, authentication and session invalidation retire stale work safely.
Delayed-response Chromium coverage proves the single-request contract for all three.
Next: exact-head CI/review, then continue bounded dashboard usability.

Candidate collection request deduplication: run, application and event reload controls
are disabled during their current authenticated page request, preventing repeated
activation from starting redundant concurrent reads. Completion, failure and context
invalidation restore the controls; delayed-response Chromium coverage verifies all
three collections together with their `aria-busy` state.
Next: exact-head CI/review, then continue bounded dashboard usability.

Candidate prompt/recovery exclusion: recovery and decision handlers consult the
independent prompt in-flight lock instead of its invalidatable generation marker.
Changing run or token during a delayed prompt GET can no longer enable a concurrent
recovery POST; Chromium proves the attempted programmatic activation sends no request.
Next: exact-head CI/review, then continue bounded candidate workflow hardening.

Candidate status/mutation exclusion: a pending status GET now blocks recovery and
decision POSTs, while either workflow mutation blocks a new status refresh. Delayed
Chromium coverage proves a programmatic recovery activation cannot cross the read and
later replace the post-action UI with a stale snapshot.
Next: exact-head CI/review, then continue bounded candidate workflow hardening.

Candidate start/workflow exclusion: a pending run-creation POST blocks status, prompt,
recovery and decision operations, and those operations block a new start. Delayed
Chromium coverage proves programmatic status activation cannot escape the lock while
the new run identity is still unresolved.
Next: exact-head CI/review, then continue bounded candidate workflow hardening.

Candidate collection loading state: owned run, application and event lists expose
`aria-busy` only while their current authenticated page request is active. Success,
failure, token/session invalidation and stale responses restore the idle state without
rendering superseded data. Chromium covers all three delayed collection requests.
Next: exact-head CI/review, then continue bounded dashboard usability.

Candidate keyboard bypass: the first focusable control is an initially off-screen
skip link that becomes visible on focus and moves focus directly to the dashboard
content. Chromium verifies keyboard activation, visible focus, the exact fragment,
and no HTTP request before normal navigation and workflow acceptance continue.
Next: exact-head CI/review, then continue bounded dashboard usability.

Candidate contextual action labels: repeated application and event view buttons keep
their concise visible labels while accessible names include a page ordinal plus the
validated, already visible record ID. The ordinal preserves uniqueness after assistive-
technology whitespace folding. Chromium verifies whitespace-colliding IDs, distinct
first/final-page names, and exact binding without adding private fields to the DOM.
Next: exact-head CI/review, then continue dashboard accessibility and usable summaries.

Candidate collection summaries: run, application and event status regions report
the exact current-page count plus whether another page is available. Singular,
plural, empty, first-page and final-page states are covered by Chromium without
exposing raw response data or implying a collection-wide total.
Next: exact-head CI/review, then continue dashboard accessibility and usable summaries.

Candidate narrow-screen layout: bounded fieldsets, wrapping snapshot/ID text and
single-column actions below 32rem. Chromium covers 320/390 px and desktop with 2000
unbroken snapshot characters and a 200-character run button; no page/pane horizontal
overflow or content truncation is accepted. API/action behavior is unchanged.
Next: exact-head CI/review, then continue dashboard accessibility and usable summaries.

Candidate dashboard navigation: six native fragment links in a named navigation
landmark, focusable destinations, visible keyboard focus and a return-to-top link.
Chromium checks every destination and keyboard activation, no HTTP requests, unchanged
token and disabled decisions. Links encode only fixed section IDs, never private data.
Next: exact-head CI/review, then continue dashboard usability and accessibility.

Run-list pagination hardening: reject duplicate/reversed IDs, items at or before
the requested cursor, and non-terminal cursors not matching a full page's last ID.
Chromium covers five malformed first pages plus replayed page one during page-two
loading; invalid pages expose no rows and preserve explicit next-page retry.
Next: exact-head CI/review, then improve bounded dashboard navigation.

Collection privacy and empty-state hardening: run/application page requests suppress
raw result rendering before validation. Chromium regressions inject top-level and
nested private extras, malformed JSON, and empty pages; assert no private text enters
the DOM, rows clear, pagination disables, and explicit reload recovers real data.
Next: obtain exact-head CI and Codex review; continue bounded dashboard usability.

Candidate session clearing delivered: explicit local clear removes credentials,
profile/start/run inputs and displayed run/application/event snapshots, invalidates
pending reads/starts and approval prompts, and performs no HTTP request. Chromium
clears while event detail is delayed, verifies empty credentials/inputs/panes and
disabled decisions, then confirms the late response cannot restore private state.
This does not revoke server credentials or cancel previously accepted work.
Accepted candidate status refreshes now advance the observed run version floor. A later
approval prompt cannot roll back behind a newer status already rendered; static and
Chromium regressions cover the composed status-to-prompt workflow.
Accepted newer approval prompts also advance that floor. A later status refresh cannot
roll back behind decision state already rendered; the inverse prompt-to-status workflow
has static and Chromium regression coverage.

Next: verify fresh review/integration once Codex review capacity is available;
continue candidate dashboard usability and bounded empty-state acceptance.

Schedule UI review P2 timezone: Intl IANA-zone formatting must agree with local
date/time at both exact UTC instants after tuple/offset validation. Unknown zones,
fixed-offset labels and browser/server timezone-data mismatches fail closed. Negative
epoch flooring preserves historical seconds. Chromium rejects contradictory/unknown
zone labels and retains DST-fold, leap-day and Monrovia second-offset acceptance.
Browser timezone database disagreement is an explicit documented display limitation.

Schedule UI review P2 consistency: local date/time/offset tuples must reconstruct
their exact UTC instants; a present end must follow start. Whole-second UTC arithmetic
plus BigInt microseconds avoids Date.parse rounding, retains year 1–99 and historical
offset seconds. Chromium rejects mismatched local tuples and equal/earlier microsecond
ends while accepting a one-microsecond interval and historical offsets.

Schedule UI review P2: Gregorian dates (including leap-century rules), clock fields,
and UTC offsets now validate semantic ranges. Instants require exact timezone-bearing
date/time with optional six-digit microseconds, not permissive Date.parse normalization.
Chromium rejects impossible local/UTC/end values, date-only/naive/millisecond inputs,
and accepts leap-day and historical second-resolution offset snapshots.

Schedule UI delivered: owned event pages and explicit details render allowlisted
text-only fields/UTC/local times and both offsets; next-page retry, malformed response
rejection and token/page/selection invalidation prevent stale/private rendering.
Chromium restart acceptance covers persisted DST-fold details, pagination retry,
private extras/errors/parse failures, identity/version/status/offset rejection and
delayed detail invalidation after token edits. No calendar actions enabled.
Next: verify reviewed integration, then candidate dashboard usability/empty-state refinement.

Schedule pagination hardening: the candidate sandbox accepts sparse owner/status event
pages that advertise a valid next cursor, while strict event-ID ordering and final-row
cursor binding continue to reject duplicate, stalled, or forged traversal. Chromium
acceptance covers the sparse continuation contract without enabling calendar actions.

Schedule HTTP collection delivered: GET /v1/candidate/schedule-events authenticates
before strict bounded limit/after parsing and request-local read-only owner queries.
Malformed escapes, duplicate/unknown/invalid inputs fail before storage; errors are
sanitized and no-store/OpenAPI match the minimal exact-time projection. Restart,
max-ID pagination/private isolation, missing storage and corrupt-owned tests added.
Next: read-only candidate event discovery/detail UI without calendar actions.

Schedule discovery groundwork delivered: RuntimeCandidateApp.list_schedule_events
returns bounded ID-keyset pages using owner-filtered read-only SQL and the existing
exact-time detail projection. Writable scheduling startup backfills owner/ID index;
reads never migrate/create storage or load private fields/claims. Restart, pagination,
isolation, input limits, corrupt owned data, missing storage and query-plan regressions.
Next: authenticated HTTP collection, then read-only candidate event discovery/detail UI.

HTTP review P2: historical IANA offsets now serialize as ISO-compatible ±HH:MM[:SS]
and OpenAPI accepts second precision. Restart HTTP regressions cover positive Amsterdam
and negative Monrovia offsets, optional ends, schema patterns and exact UTC reconstruction.

Scheduling HTTP delivered: authenticated GET /v1/candidate/schedule-event?event_id=...
reads only the bearer's owned event through request-local read-only storage. Strict
single-parameter/domain identity validation precedes storage; missing/foreign 404,
sanitized failures, no-store and OpenAPI are covered. Restart/DST/microsecond/private
isolation, malformed query, missing-store and corrupt-owned-event regressions added.
Next: bounded owned event discovery and read-only candidate UI, without calendar actions.

Integration P2: HumanScheduleView preserves nonzero microseconds in local start/end
time strings, matching exact persisted UTC timestamps. Whole-second strings remain
unchanged. Restart/DST-fold regressions now cover both precision levels and optional ends.

Scheduling visibility groundwork: RuntimeCandidateApp.get_schedule_event reads
one owned event using SQL ownership filtering and existing read-only storage.
Reuses domain scalar validation and HumanScheduleView for exact UTC/local dates,
times and both offsets across DST. Provider/application IDs and action claims are
not loaded. Restart, foreign-corruption isolation, missing-storage, malformed-owned
fields/indexes, input and closed-runtime tests cover it. Next: authenticated HTTP
event contract, then candidate UI discovery/detail without calendar actions.

Prompt-binding CI follow-up: legacy browser fake now emits schema_version,
action_kind and allowed_decisions so the existing successful approval scenario
exercises the full contract alongside malformed-prompt rejection.

Integration review P2: loaded approval prompts must match the selected run and the
complete versioned wire schema before storing/rendering or enabling decisions.
Malformed/misrouted prompts never enter the raw result pane. Chromium exercises
identity, schema, version, kind, title, details, fingerprint, decision and extra-field
failures, then verifies a fresh valid prompt can still approve the selected run.

Integration review P2: history UI now checks each status pair against the domain
lifecycle map, not merely known enum values/adjacent continuity. Chromium rejects
skipped stages, self transitions and transitions from terminal states before render.

Candidate history UI delivered: explicit Load application history after detail
selection renders only bounded allowlisted transition fields/version. Empty state,
retry, malformed payload rejection and detail/page/token invalidation are supported.
Chromium restart acceptance covers persisted history, private-field/parse-error
redaction and delayed-response invalidation. Next: verify reviewed integration,
then candidate-facing interview/scheduling visibility without calendar actions.

HTTP history delivered: GET /v1/candidate/application/history?application_id=...
reuses detail validation/authentication and reads owner-only bounded lifecycle
transitions through request-local read-only storage. No private children or action
controls exposed. OpenAPI/no-store, restart/Unicode/foreign isolation, invalid-query,
auth/method/backend-failure regressions cover the boundary. Next: read-only history UI.

Candidate history groundwork: read-only owner-only runtime history exposes bounded
sequence/from/to/time transitions and state version, not notes/metadata/operation IDs.
One transaction pins owner/snapshot/events; domain validation checks continuity,
chronology, sequence, serialization and version before returning anything. Restart,
private-corruption isolation, malformed-owned-history and no-create tests cover it.
HTTP endpoint delivered above; next: read-only candidate history UI.

Detail UI review follow-up: all suppressed-raw request failures, including JSON
parse/network errors, are replaced with a generic error before reaching the shared
error renderer. Chromium injects malformed JSON with a private sentinel and requires
only the generic message, no detail and no sentinel anywhere in the DOM.

Detail UI review P2: disable shared raw-result rendering for detail requests before
validation/projection. Only allowlisted fields enter the detail pane; detail HTTP
failures use a generic error instead of backend message text. Chromium regression
injects extra top-level/nested private fields and requires their absence from the DOM.

Candidate detail UI delivered: explicit View application reads the authenticated
detail endpoint and renders allowlisted minimal fields/timestamps as text only.
Selection/page/token generations prevent stale detail resurrection. Failure clears
detail and permits explicit reselection. Chromium restart acceptance covers success,
retry, malformed identity and token changes. No approval or execution controls added.
Next: scoped read-only candidate application history projection.

HTTP detail review P2: reject truncated/non-hex raw percent escapes before parsing
or opening storage. Regression cases cover malformed names/values and mixed valid
escapes; correctly percent-encoded literal percent IDs still round-trip after restart.

HTTP application detail delivered: GET /v1/candidate/application?application_id=...
authenticates before strict query validation/storage and returns the minimal owned
snapshot. Duplicate/unknown/empty/padded/oversized/invalid-Unicode queries fail closed;
foreign/missing rows share 404. Restart tests cover max emoji and opaque reserved
characters, corrupt foreign/private records and byte-identical storage. OpenAPI and
no-store match the contract. Next: candidate detail UI and scoped history projection.

Integration review P2: application projection identifiers reject unpaired Unicode
surrogates before opening storage or binding SQL. Regression coverage checks both
surrogate ranges for application and authenticated owner identities against a missing
database; valid maximum-length emoji IDs remain supported.

Candidate detail groundwork: programmatic `get_application` returns one versioned,
minimal owner-only snapshot through existing read-only storage. Foreign and missing
IDs share an identical failure, even with corrupt foreign rows. Restart, private
child omission, validation-before-storage and closed-runtime regressions cover it.
Next: authenticated HTTP detail and explicitly scoped candidate history views.

This document is the prioritized execution queue for CareerAgentAI. Codex should take the highest-priority unfinished item that is not blocked and deliver it as one coherent, verified unit.

### Release scope clarification

The eight completed units cover the autonomous backend core. `SPEC.md` now records
its implemented contracts and release exclusions; `PROJECT_PLAN.md` retains the
broader web/mobile/provider/deployment roadmap. Completed core work does not imply
that the public product is complete.

Parent integration commit `44bcc50907ce2827e1612fecbe16f1ac81dca2cb` passed
GitHub CI #899 with 635 tests and 91.72% coverage, and its exact-head Codex review
found no major issues. Any documentation commit after that evidence must pass its own
exact-head CI and Codex review before integration. The resulting integration HEAD must
then receive fresh release evidence before the final explicit approval to merge into
`main`. Subsequent product delivery needs separate acceptance criteria for the user
interface, real providers and deployment.

## 1. Crash-safe idempotency for consequential external actions

Status: **COMPLETED**

Goal: guarantee that restart/retry behavior cannot silently duplicate a real-world action such as an application submission or recruiter message.

Acceptance criteria:
- [x] Introduce an explicit external-action operation model with stable operation/idempotency ID.
- [x] Add repository abstraction for external-action operations.
- [x] Add SQLite persistence with parameterized SQL and appropriate indexes.
- [x] Model at least: prepared, in_progress, succeeded, failed, reconciliation_required.
- [x] Persist intent before adapter execution.
- [x] Persist terminal outcome after execution.
- [x] On restart, do not blindly repeat ambiguous in-flight operations.
- [x] Add tests for duplicate invocation, crash/restart recovery, failure, and malformed persisted state.
- [x] Maintain >=90% total coverage.
- [x] Document the contract.

Delivered: a provider-neutral adapter boundary, mandatory explicit approval at execution,
atomic SQLite state transitions, terminal duplicate suppression, and safe recovery of
ambiguous in-flight work. No real provider adapter or credential is configured.

Verification: GitHub CI verified all 217 tests passing with 90.67% total coverage.

## 2. Durable long-term career memory

Status: **COMPLETED**

Goal: replace purely in-memory career memory with a durable provider-neutral boundary.

Acceptance criteria:
- [x] Define durable memory repository interface.
- [x] SQLite implementation.
- [x] Versioned/validated JSON-safe serialization.
- [x] Retrieval by user and memory type.
- [x] Restart tests.
- [x] No unsafe deserialization.
- [x] Existing `MemoryEngine` contract preserved or migrated explicitly.

Delivered: a provider-neutral memory repository boundary, compatible in-memory
default, and restart-safe SQLite implementation. Persisted values and metadata are
strict JSON, carry an explicit serialization version, and are validated when written
and loaded. Records can be queried deterministically by user and memory type.

## 3. Application tracker

Status: **COMPLETED**

Goal: persist and track each job application across its lifecycle.

Acceptance criteria:
- [x] Application aggregate and lifecycle states.
- [x] Repository boundary and SQLite implementation.
- [x] Link application to job/company and external-action operation IDs.
- [x] Timeline/history events.
- [x] Duplicate prevention.
- [x] Query/filter support.
- [x] Tests and documentation.

Delivered: an immutable, validated application aggregate with explicit lifecycle
transitions, chronological history, optimistic concurrency, unique candidate/job
applications, and stable links to company and crash-safe external-action operation
IDs. The provider-neutral repository has in-memory and restart-safe SQLite adapters;
SQLite storage uses versioned strict JSON for event metadata and deterministic
filtering and ordering. No external action is executed by the tracker.

Next priority: communication adapter.

## 4. Communication adapter

Status: **COMPLETED**

Goal: introduce a provider-neutral communication layer for recruiter/employer messages.

Acceptance criteria:
- [x] Adapter protocol for draft/send/read/reply primitives.
- [x] Safe dry-run/fake provider.
- [x] Human approval gate before real send.
- [x] Idempotency integration.
- [x] Thread/conversation identifiers persisted.
- [x] Input sanitization and failure handling.
- [x] No production credentials in repository/tests.

Delivered: a provider-neutral communication boundary and deterministic no-I/O fake,
strict validated plain-text message models, and restart-safe SQLite storage for
message, thread, and reply-to identifiers. Send/reply actions always pass through
the existing approval-gated external-action service. Duplicate requests reuse their
durable result, failures remain safely terminal, and ambiguous in-flight actions are
held for reconciliation without another provider call. No real provider, credential,
or network send is configured. Review hardening also prevents a new operation ID from
resending an outbound message, validates provider delivery results against their
prepared intent, applies strict deterministic message typing, and orders persisted
threads by timezone-aware instants. A durable atomic draft-to-operation claim prevents
stale and concurrent competing sends immediately before provider execution. Failures
after possible provider success now require reconciliation rather than being recorded
as safe failures. Successful reply retries reuse their durable result across restarts;
only an explicit pre-delivery provider failure releases the delivery claim for a new
deliberate operation, while ambiguous outcomes remain locked.
Concurrent identical message inserts converge on the durable winning row; conflicting
reuse of a message ID remains rejected.
Thread ordering preserves exact microsecond instants through a legacy-compatible UTC
epoch backfill, and malformed lone Unicode surrogates are rejected at the domain edge.

Next priority: scheduling and interview coordination.

## 5. Scheduling and interview coordination

Status: **COMPLETED**

Goal: model interview/trial-day scheduling and present exact employer, address, date, and time when human participation is required.

Acceptance criteria:
- [x] Scheduling domain model.
- [x] Calendar adapter boundary.
- [x] Human gate for accept/decline/reschedule.
- [x] Time-zone-aware storage.
- [x] Conflict handling.
- [x] Tests for restart and duplicate events.

Delivered: a provider-neutral scheduling domain for interviews, trial days, phone/video
calls, and other human-participation events; a deterministic no-I/O calendar adapter;
and restart-safe SQLite persistence. Events retain employer, location, application and
provider identifiers, exact UTC instants, and their presentation timezone. Human-facing
projections expose employer, event type, address/link, local date/time, timezone, UTC
offset, and status. Accept, decline, and reschedule actions require explicit human
approval and use the crash-safe external-action service. Durable per-event action
claims suppress stale/concurrent duplicate responses; explicit pre-provider failures
can be retried deliberately, while uncertain or post-provider outcomes require
reconciliation. Conflict detection is deterministic and persisted state is strictly
validated after restart.

Next priority: real signal-source adapters and employer intelligence.

## 6. Real signal-source adapters and employer intelligence

Status: **COMPLETED**

Goal: replace static-only proactive opportunity input with real provider adapters while keeping scoring deterministic and explainable.

Acceptance criteria:
- [x] At least one production-capable signal provider boundary implementation.
- [x] Provenance and observation timestamps.
- [x] Rate/error handling.
- [x] Deduplication.
- [x] Employer intelligence aggregation.
- [x] No fabricated signals.

Delivered: a production-capable HTTPS RSS/Atom opportunity-signal adapter for configured
company-owned news feeds. Signals are emitted only from actual parsed feed entries that
match explicit deterministic rules. Each signal retains an entry/feed provenance URL,
provider-native external identity when available, publication/fetch observation time,
and matched evidence keywords. Collection is request-rate-limited, response-size
bounded, fail-soft across sources, and exposes sanitized per-source errors. Stable
provider identities are deduplicated before employer aggregation and before opportunity
scoring so repeated observations cannot inflate a score. Employer intelligence groups
the retained evidence by company with latest observation time, signal types, and
provenance sources. No synthetic signal is created when source evidence does not match.

Next priority: end-to-end autonomous career loop.

## 7. End-to-end autonomous career loop

Status: **COMPLETED**

Goal: connect search -> decision -> resume/application preparation -> approval -> communication -> tracking -> interview coordination.

Acceptance criteria:
- [x] Bounded long-running loop.
- [x] Durable recovery.
- [x] Idempotent external actions.
- [x] Clear human-action events.
- [x] End-to-end integration tests with fake providers.
- [x] No duplicate application/message after restart.

Delivered: a bounded durable state machine connects ranked search, deterministic
career decision progression, resume preparation, application preparation, explicit
human approval, crash-safe application submission, optional outbound communication,
application tracking, and interview coordination. Active loop state uses versioned
strict JSON in SQLite and can recover both human-gated states and already-approved
nonterminal phases after restart. Application submission has its own provider-neutral
adapter and no-I/O fake, executes through the existing external-action coordinator,
and uses the stable application identity for idempotency rather than a transient run
ID. Existing communication and scheduling services retain their own crash-safe
idempotency and reconciliation contracts. Human-action events expose the precise
decision being requested, including the exact typed application artifact and its
SHA-256 digest before submission plus exact interview employer/location/local time.
The approved application artifact is persisted in restart-safe loop state and copied
into the crash-safe external-action intent so provider execution is cryptographically
bound to the content the human saw. Interview coordination requires candidate
ownership and compatible application linkage. End-to-end fake-provider tests exercise
process restarts and verify that tracked applications and outbound messages are not
duplicated. A later run is prevented from resubmitting a user/job application that has
already progressed beyond draft.
Durable execution leases are heartbeat-renewed during long-running steps so a second
worker cannot reclaim an active run mid-provider-call. Snapshot persistence failures
after already-completed external actions remain resumable, and ambiguous application
submission outcomes enter an explicit reconciliation gate. Provider-verified success
is finalized without another submit call; provider-verified no-effect outcomes reopen
the same stable idempotency operation for a deliberate retry.
The same explicit reconciliation pattern covers ambiguous recruiter-message delivery
and interview/calendar responses, preventing uncertain external effects from becoming
terminal loop failures.

Next priority: production hardening.

## 8. Production hardening

Status: **COMPLETED**

Acceptance criteria:
- [x] Structured logging and correlation IDs.
- [x] Configuration validation.
- [x] Database migration strategy.
- [x] Observability for failed/stuck runs.
- [x] API surface and OpenAPI where applicable.
- [x] Security review of external inputs and secrets.
- [x] Release/deployment documentation.
- [x] Full CI green at >=90% coverage.

Delivered: bounded structured JSON logging with correlation scopes and credential-key
redaction; strict environment-driven runtime configuration with safe external-effect
defaults; a read-only SQLite operational probe for failed, ambiguous, and stale work;
and an authenticated WSGI operational endpoint with a matching OpenAPI 3.1 contract.
A versioned SQLite migration runner records immutable SHA-256 checksums, applies each
migration transactionally, and refuses destructive migrations without explicit
approval. Deployment, migration, rollback, and security-review documentation defines
the production operating contract. The complete GitHub CI suite remains above the
project's 90% coverage floor.

## Completion definition

### Exact-head release review follow-up

Review of `100acf2e8d` found an ownerless approval/reconciliation boundary (P1) and
SQLite query casing that could disable durable heartbeat renewal (P2).

- [x] Require caller identity on all existing autonomous-loop entry points and
  compare it with the durable owner before state disclosure or mutation.
- [x] Exercise foreign approve/decline after restart at every approval gate and
  reject missing/invalid identities and cross-user resolver/recovery/read calls.
- [x] Use SQLite-reported actual database backing in both renewal repositories,
  avoiding URI reinterpretation for casing, decoded tokens and repeated query keys.
- [x] Open worker and renewal connections with consistent explicit URI semantics.
- [x] Document the required caller API migration and URI filename behavior.

Verification: full local suite passed with 611 tests and 91.69% coverage (90% floor).
Regression cases compare SQLite-reported backing for ordinary, case-variant,
percent-encoded, repeated-key and fragment-bearing URI filenames. Owner tests cover
approve/decline and all three ambiguous-outcome gates across process restart.

Additional P1 follow-up: production runtime validation now asks SQLite for actual
URI backing, preserves URI text, and rejects encoded/fragment-bearing memory
paths and invalid URIs. Durable case-sensitive and repeated-key paths remain
accepted. Local verification: 623 tests passed with 91.71% coverage.

The subsequent exact-head review found percent-encoded NUL bytes could make SQLite
truncate a URI filename. Runtime validation now rejects raw or decoded NUL bytes
before opening the database URI, with coverage in every runtime environment.

Release review of `c61a1a6fe6` found live job discovery bypassed the runtime network
kill switch. Job providers now use the same execution-boundary guard as employer
signals, and default `AgentFactory` job-search composition is network-disabled unless
an explicitly enabled validated runtime configuration is supplied.

Release review of `87696564b7` found the new public `RuntimeConfig` annotation was
unavailable to runtime introspection. The factory now imports that type from the
cycle-safe config module at module scope, with regression coverage for
`typing.get_type_hints()` on both annotated factory methods.
The runtime package also advertises and caches its lazy composition exports so
`dir()` and `inspect.getmembers()` preserve the established public API surface.

## 9. Operational service composition

Status: **COMPLETED**

Goal: turn the existing read-only operational API into a safely composable deployment
unit without adding a real provider or crossing an external-action boundary.

Acceptance criteria:
- [x] Validate production runtime configuration before opening the service database.
- [x] Require a deployment-secret bearer token without storing it in `RuntimeConfig`.
- [x] Compose the SQLite probe, API service, and WSGI adapter through one public root.
- [x] Use request-local SQLite connections that are safe under threaded WSGI servers.
- [x] Open operational inspection read-only so missing storage cannot be masked.
- [x] Add regression tests for health, authenticated inspection, invalid secrets, and cleanup.
- [x] Document the deployment contract.

Delivered: `build_operational_app_from_env()` validates environment and operational
authentication, then wires the configured SQLite database to the read-only probe and
WSGI API. Each request opens and closes SQLite in its own execution thread, and the
runtime rejects new requests after idempotent shutdown. Invalid bearer tokens fail
before runtime validation can probe a SQLite URI or create a database file. Liveness
and routing do not open SQLite; inspection failures stay inside the sanitized API error
boundary. Inspection uses SQLite read-only mode, so lost storage is never replaced by
an empty database. Runtime URI classification is side-effect free, including for
valid writable URI text, so composition cannot recreate lost storage before the
read-only probe executes. Empty and `:memory:` URI paths fail the production durability
gate regardless of an explicit `ro`, `rw`, or `rwc` mode. No network
provider, consequential action, production
credential, or server process is enabled by this composition.

The latest exact-head review also identified SQLite's `vfs=memdb` backend as an
ephemeral database despite its non-empty URI path. Production validation now rejects
that VFS using SQLite's percent-decoded, last-value-wins query semantics, with
regression coverage for encoded and repeated parameters.

## 10. Candidate-facing approval contract

Status: **COMPLETED**

Goal: define the security boundary a future approval UI must use before adding any
web interface or write endpoint.

Acceptance criteria:
- [x] Expose only the pending action, not the full candidate profile or loop request.
- [x] Bind each response to the owner, run, durable state version, and displayed action.
- [x] Use a strict versioned response schema with explicit approve/decline values.
- [x] Reject stale, foreign, malformed, or action-mismatched responses.
- [x] Keep the contract independent of HTTP and consequential provider adapters.

Delivered: `CandidateApprovalPrompt` produces a minimal JSON-safe view of the pending
human action. Its SHA-256 fingerprint covers the exact action kind, title, and details
shown to the candidate. `CandidateApprovalSubmission` rejects ambiguous booleans,
unknown fields, unsupported schema versions, malformed digests, and non-explicit
decisions. The prompt is a deeply immutable canonical snapshot. Ordinary approvals are
atomically revalidated and persisted under the existing execution lease without
reducing the response to an unbound boolean; stale concurrent responses therefore
cannot approve a later gate. Reconciliation actions remain excluded because they need
provider-verified, kind-specific outcomes. No write endpoint, provider, or action
execution is introduced.

Delivered: an authenticated dependency-free WSGI boundary reloads the owner-scoped
durable prompt and submits the strict approval contract immediately before the existing
atomic resume gate. It fails closed on incomplete or oversized bodies, hides foreign
and missing runs identically, returns no-store responses, and publishes a matching
OpenAPI 3.1 contract. Regression tests cover authentication-before-storage, owner
isolation, URL/payload binding, bounded parsing, incomplete reads, and API discovery.

Delivered: a candidate-service composition root requires the explicit
`CAREER_AGENT_CANDIDATE_SANDBOX=true` gate and refuses network-provider or
consequential-action runtime flags. It owns durable SQLite loop state, accepts only an
injected bearer resolver and job seeds, and wires deterministic no-I/O application,
communication and calendar adapters. Runtime lifecycle and fail-closed configuration
paths have regression coverage. Memory-backed storage is rejected, and each WSGI
request builds repositories over a connection opened in its own worker thread. No
storage is opened for unauthenticated or unroutable API requests. No production
credentials or real providers are used.

Crash recovery hardening: authenticated candidates can invoke the owner-scoped
`POST /v1/candidate/runs/{run_id}/continue` endpoint to resume an already-approved
non-human phase after process failure. Human-gated runs remain blocked with 409,
foreign runs remain undisclosed, and the operation opens storage only after auth.
Recovery refusal uses a dedicated human-gate error so a concurrent execution lease
or unexpected runtime failure cannot be mislabeled as pending human action. The
OpenAPI contract enumerates both human-gate and execution-conflict `409` payloads.

Delivered: the sandbox-only `POST /v1/candidate/runs` endpoint authenticates before
reading its body or opening storage, derives ownership exclusively from the bearer
identity, and accepts a strict versioned schema containing only a stable run ID,
keyword, bounded candidate profile, and optional location. Duplicate run IDs return a
sanitized conflict; provider, credential, messaging, calendar, and action-control
fields are rejected. End-to-end composition coverage starts a durable run through
HTTP and reads its approval gate after restart-safe persistence.

Release hardening scopes each caller-supplied idempotency ID to the authenticated
owner before persistence and returns the resulting opaque durable run ID. Equal
client IDs from different candidates no longer conflict or reveal foreign state.
Runtime schema-version parsing also accepts every JSON numeric representation of the
OpenAPI integer constant `1`, while continuing to reject booleans and other values.
Numeric JSON lexemes are parsed exactly, canonical owner identities feed the scope,
and an identical lost-response retry returns the existing run without new execution.
If two identical starts race between lookup and insert, the losing request reloads and
returns the durable winner; a different request still fails closed as a conflict.
HTTP and programmatic runtime starts use the same owner-scoped transition, preventing
mixed entry points from creating a second run under the raw caller ID.
Upgrade compatibility probes a caller's legacy unscoped ID through an owner-checked,
request-matching replay path before creating a scoped run. Unsupported decimal
exponents are classified as invalid input at both JSON endpoints rather than 500s.
New durable IDs use a `scoped-v2:` generation namespace longer than the legacy input
limit, while owner-checked replay preserves transitional SHA-256 scoped runs. This
prevents a legacy caller from pre-seeding another owner's derived key. Rollback to a
pre-scope build is forbidden after any scoped start; recovery must roll forward.
Because pre-scope workers cannot understand owner-scoped keys, mixed-version serving
is forbidden. Runtime startup requires an explicit drain-and-replace cutover gate and
the deployment protocol records the required worker drain, verification, and rollback
ordering.

Delivered: authenticated read-only run-status discovery exposes only a strict
versioned status projection. Ownership is checked before projection; foreign and
missing IDs return identical responses. Reads do not advance or save state or claim
execution. The request opens existing SQLite state read-only and checks durable owner
metadata before private-payload decoding, preventing missing-store recreation and
foreign corruption disclosure. Restart/thread, human/reconciliation/terminal,
authentication, method and sanitized-failure regression tests cover the boundary and
published OpenAPI schema.

Delivered: a candidate-facing sandbox interface now uses the existing start, status,
recovery and prompt-bound approval contracts. It keeps bearer credentials only in
page memory, renders server data through text-only DOM APIs, and submits the exact
run ID, state version, and action fingerprint that the candidate inspected. Static
delivery has no-store, anti-sniffing, no-referrer and restrictive CSP headers; tests
cover the route, security contract, method boundary, and absence of browser storage.
Merge into `main` still requires explicit user approval.

Release review hardening: all run-derived application, communication and interview
identifiers now use a deterministic bounded namespace when a caller supplies a long
programmatic run ID. The full 200-character run contract remains accepted without
allowing later phases to fail on suffixed child identifiers; short-ID compatibility is
unchanged and regression coverage exercises the maximum-length restart-safe flow.
The `run-child:` namespace is reserved at new-run creation. Existing reserved-prefix
runs retain their legacy operation keys and replay durable outcomes after restart.
Long-run creation rejects an existing legacy namespace alias before persisting intent.
Retained application, message and external-action rows preserve that reservation even
after the legacy loop snapshot is deleted.

The project is not considered complete merely because modules exist. Completion requires a verified end-to-end flow that safely survives restarts, prevents duplicate consequential actions, and stops at explicit human gates for real-world decisions.

Approval API hardening: duplicate JSON members are rejected before submission
validation or durable resume, including repeated decisions and escaped names.
Delivered: CI executes the sandbox start, prompt inspection, prompt-bound approval,
runtime/server restart, and durable status recovery flow in a fresh headless Chromium
session against the sandbox-gated SQLite composition. The test verifies exactly one
successful `application.submit` row with a `fake:` provider ID; no messaging or calendar
action is exercised, so it cannot send applications, messages, or calendar changes.

Delivered: a deployable candidate-service startup validates the IP listener, port,
secret bearer token and owner identity before binding; it retains the sandbox/cutover
and no-I/O gates, uses constant-time authentication, and closes the listener/runtime on
SIGTERM, interruption, or bind failure.

Delivered: the candidate service now exposes public, non-cached liveness and readiness
routes. Readiness opens the configured durable SQLite database read-only and fails with
a sanitized `503` without creating missing storage; candidate workflow routes remain
behind bearer authentication.

Delivered: the candidate service now has a minimal container boundary that runs as
numeric UID/GID `10001:10001`, keeps network/consequential-action switches disabled,
and writes only to an explicit durable data mount. CI builds and starts the image with a
read-only root filesystem and constrained temporary filesystem, then verifies the
non-root identity plus live health/readiness probes without real I/O.

Delivered: release CI pins every third-party action by immutable commit, records the
exact source commit and built container's content-addressed image ID, generates and
validates an SPDX 2.3 SBOM, retains the vulnerability report, and checksums the complete
evidence bundle. A pinned scanner fails the build for fixed critical vulnerabilities;
evidence is uploaded under the exact source commit only after the runtime smoke passes.
Checkout and evidence use the same exact SHA, repository-local scanner configuration is
disabled through runner-owned explicit configs, and the SBOM is validated against the
vendored official SPDX 2.3 JSON schema after verifying its upstream SHA-256. The evidence
pipeline runs in a clean job that never executes PR-controlled pytest code, preventing
cross-step environment poisoning. Python validation also runs isolated from runner-owned
temporary storage outside the untrusted checkout, preventing repository module shadowing.
Release evidence runs only after reviewed code reaches the integration branch; pull
requests cannot use a modified workflow definition to fabricate trusted evidence, while
their complete test and coverage gate checks the merge result before merge. Integration
release evidence explicitly depends on that test job succeeding.
The gate does not publish an image, use production
credentials, or enable real actions.

The next product priority is promotion and rollback integrity: publish immutable
candidate artifacts to a non-production registry, attach provenance/attestation, and
verify digest-only deployment without enabling real providers or consequential actions.

Promotion-contract groundwork: release CI now emits a canonical versioned
`candidate-release-manifest.json` binding the reviewed source commit and local Docker
image/config ID to SHA-256 digests of the exact identity, SBOM and vulnerability evidence.
The parser rejects duplicate/unknown fields, incomplete evidence, mutable identifiers
and any false publication status. Registry publication, registry manifest identity and signed
provenance remain the next isolated unit; the current artifact must not be represented
as a published deployable image.

Delivered in the registry-contract unit: a canonical non-production publication receipt
binds the reviewed source commit, promotion-manifest checksum, immutable registry
manifest reference, and provenance checksum. Digest-only deployment validation rejects
tags, alternate repositories, and digest substitution. Real registry publication and
provenance generation remain intentionally outside this credential-free unit; CI wiring
to a sandbox registry is the next promotion priority.

Delivered in the sandbox-publication unit: trusted integration CI starts a pinned,
ephemeral localhost registry, pushes the candidate under an exact-source tag, derives
the registry manifest digest from the completed push, removes the tag locally and pulls
the candidate back by digest. The release bundle records the digest-only reference,
canonical provenance and non-production publication receipt and checksum-verifies all
three. The registry is destroyed after the job and no external registry, credential or
deployment is used. The next isolated promotion priority is a dry-run promotion/rollback
plan that accepts only this revalidated receipt and preserves the prior digest as the
rollback target.

Delivered in the dry-run promotion-plan unit: a canonical non-production,
non-executable plan revalidates the manifest, provenance and publication receipt before
binding its exact digest-only promotion target to a distinct immutable rollback target
in the same trusted repository. Exact-match guards reject either target being
substituted. No registry, orchestrator, credentials or deployment adapter is present.
The next isolated promotion priority is a provider-neutral execution port with explicit
human approval, idempotency and uncertain-outcome reconciliation, initially backed only
by an in-memory fake.

Delivered in the promotion execution-port unit: the exact dry-run plan is persisted as
an external-action intent before execution, literal human approval is required, a stable
operation ID suppresses duplicate execution, and restart or provider-result mismatch
moves the transition to reconciliation rather than retrying. Independent reconciliation
can confirm the exact durable outcome or safely return a verified no-effect operation to
prepared state. A success requires independently observed target and rollback references
that exactly match the durable plan. The only adapter is deterministic, in-memory and
no-I/O. Unclassified provider exceptions are treated as ambiguous unless explicitly
identified as pre-execution failures, and identical reconciliation decisions are
restart-safe to replay. The next
isolated priority is an authenticated candidate/operator approval projection for this
release action; no real orchestrator adapter or deployment credential may be added yet.

Delivered in the operator approval-contract unit: only prepared dry-run promotion
operations can be projected, the exact `release:promote:dry-run` scope is mandatory,
and approve/decline submissions are rebound to the current durable intent before use.
The fingerprint covers the authenticated operator, operation ID and visible transition,
so foreign, under-scoped, stale and substituted decisions fail closed. The contract is
transport-neutral and performs no external action. The next isolated priority is a
sandbox-only authenticated HTTP boundary that consumes this contract without adding a
real orchestrator adapter or deployment credential.

Delivered in the sandbox HTTP-boundary unit: authenticated operators can fetch the
immutable promotion prompt and submit approve/decline decisions through a strict,
documented WSGI endpoint. Operator identity, scopes, and URL operation identity are
bound server-side; malformed, under-scoped, stale, substituted, or ambiguous JSON
requests fail closed. The endpoint validates intent only and cannot execute a
promotion. Backend authentication and operation-read failures are isolated from
request validation: even ValueError, TypeError and PermissionError return sanitized
500 responses, while invalid requests and insufficient scopes retain 400/403.
Persisted-intent projection failures, including malformed payloads and bad plan
checksums, also return sanitized 500 responses for both GET and POST.
Scope authorization precedes repository access to prevent operation enumeration.
Non-prepared operations return 409, and OpenAPI describes both JSON success bodies.
Foreign workflow actions return 404 regardless of lifecycle state; release scope
cannot reveal their state. OpenAPI also defines JSON error contracts for all statuses.
Delivered: PromotionApprovalReceiptService persists immutable approve/decline decisions
and atomically claims approval before the fixed no-I/O dry-run executor. Restart,
replay, scope/identity, stale fingerprint, and immutable-decline regressions are covered.
Claimed receipts are never automatically reused after a crash.
Explicit recover_claim() classifies mid-execution crashes for reconciliation without
adapter I/O; SQLite restart tests cover unauthorized recovery and repeated recovery.
The receipt service is exported from the public release package.
Recovery covers both receipt/executor boundaries: claimed but not started receipts
require inspection, while durable success completes the receipt only after exact
result validation. Neither path calls the adapter; repeated recovery is idempotent.
Durable success results must contain exactly the four execution evidence fields;
recovery never fills omitted evidence from dataclass defaults.
Delivered: optional HTTP receipt composition durably records validated decisions,
preserves identical retry behavior, returns 409 for conflicting decisions and sanitized
500 for receipt backend failures. SQLite restart tests prove recording does not execute.
Delivered: authenticated POST-only execute-dry-run/recover-dry-run routes consume
durable approvals or inspect interrupted execution via the fixed no-I/O service.
Strict version-only JSON, sanitized errors, replay conflicts and OpenAPI are covered.
HTTP regression coverage also verifies missing/under-scoped/foreign operators on
both execution routes and idempotent SQLite restart recovery without adapter calls.
Execution HTTP errors distinguish explicit lifecycle conflicts (409) from corrupt
durable receipts/plans (sanitized 500), with no durable mutations on corruption.
Delivered: explicitly gated operator sandbox runtime with injected authentication,
durable request-local SQLite, fixed no-I/O execution and deterministic cleanup.
Integration tests cover approval/execute across runtime restart, replay/recovery,
concurrent request threads, policy rejection and response-failure cleanup.
Startup also verifies main-database writability with transactional DDL rolled back
before returning; read-only/immutable URIs fail composition without changing data.
Delivered: loopback-only operator HTTP entrypoint with startup auth/listener
validation, fixed dry-run scope, constant-time bearer comparison and context-managed
shutdown. Actual HTTP smoke covers approval, runtime restart, execution, replay and
recovery; invalid startup and listener-bind cleanup are regression-tested.
Delivered: operator-service public GET-only liveness and read-only schema readiness,
sanitized unavailable responses and no replacement DB creation. Startup initializes
operation schema before binding. HTTP smoke and missing/empty/corrupt/ready storage
regressions prove probes do not mutate state; service OpenAPI includes both probes.
Readiness validates all eight repository read columns, rejecting partial legacy
schemas rather than reporting ready before workflow reads fail.
Readiness also requires a single-column non-partial unique operation-ID index.
Immutable schema snapshots avoid sidecar creation; WAL/URI configurations report
unavailable rather than ignoring live WAL evidence or writing checkpoints.
Operator-service container smoke is now defined in the trusted integration release
job before evidence upload: the same built image runs non-root with no external
network, a read-only root filesystem, private temporary storage and synthetic auth.
It checks public probes, authentication, database permissions and graceful SIGTERM.
The container scenario also seeds a synthetic intent through the repository, records
prompt-bound approval via HTTP, restarts the same container/volume, and checks dry-run
execution, replay conflict and safe recovery. No HTTP intent creation or live adapter
is enabled. Its integration CI passed on f3891a3.
Abrupt-process regression now exits a real SQLite worker without cleanup after the
receipt claim, inside the adapter, and after durable success. Recovery classifies
ambiguous claims for reconciliation, preserves recorded success, rejects consumption
replay and never invokes the recovery process's adapter. This is process-loss evidence,
not a power-loss/filesystem durability guarantee or a real deployment test.
Operator-facing GET status visibility now exposes a minimal authenticated operation
snapshot without execution, recovery classification, private payload or errors.
It is explicitly not approval-receipt state or permission to retry. Regression tests
cover every lifecycle state, auth-before-storage, method gates and corrupt intent.
HTTP restart coverage proves prepared status survives startup without database
mutation. The container smoke now checks exact prepared/succeeded snapshots around
execute, replay conflict and recovery, no-store and byte-identical storage after GET,
then restarts again to verify retained terminal status. Embedded Python smoke scripts
are executed by a regression against the real local HTTP composition; Docker evidence
still requires reviewed integration CI. Next: verify this expanded release-job smoke.
Operator sandbox UI now offers status and prompt-bound approve/decline with credentials
only in tab memory, stale-prompt invalidation and no execution/recovery controls.
It is served only by the explicitly gated runtime with restrictive no-store/CSP headers.
Service OpenAPI documents the public static HTML GET route, no-store response and
empty 405/Allow: GET contract; a regression prevents this surface becoming undiscoverable.
Browser acceptance now covers both approve and decline, closes the original service,
then reopens the same SQLite store: approval permits one no-I/O execution and rejects
replay; decline denies execution and leaves the operation prepared. UI decisions alone
never execute. Chromium evidence is required from CI, not local skipped browser tests.
Next priority: candidate-facing workflow dashboard beyond sandbox approval controls.
First dashboard slice: candidate run overview renders authenticated status snapshots
with decision-needed/in-progress/finished, phase, version and durable ID. Only the
latest matching response may update it; context changes and other results clear it.
Chromium acceptance covers waiting and terminal snapshots across runtime restart.
Next dashboard slice: candidate-owned run discovery/listing, not local browser storage.
Delivered backend discovery boundary: RuntimeCandidateApp.list_run_statuses reads
bounded owner-only keyset pages through the existing read-only status projection.
SQL ownership filtering precedes payload parsing; tests cover foreign corrupt data,
limits, pagination/restart, closed runtime, and byte-identical/missing storage.
Next: authenticated HTTP collection contract and UI selection of owned runs.
HTTP collection delivered at GET /v1/candidate/run-statuses with auth-before-storage,
strict bounded limit/after query parsing, no-store, sanitized backend errors and OpenAPI.
Regression tests cover real SQLite composition plus invalid/auth/method boundaries.
Next: UI list pagination and explicit selection with context invalidation.
Integration review P2 follow-up: failed next-page requests retain the attempted cursor
for explicit retry; only the current list generation can restore it. Token changes
still discard every cursor. Chromium acceptance injects a 503 then retries page two.
Delivered sandbox UI discovery: load owned run pages, next-page cursor, text-only
selection buttons, token-change clearing and stale-response/selection guards.
Chromium restart acceptance traverses 27 owned runs and selects the retained terminal
run without approval or execution. Next: richer candidate application/tracker views.
Candidate UI auth-context hardening: token edits now clear prompts/results and revoke
pending start selection. A generation guard rejects late responses even if inputs are
changed back; browser regression requires a fresh prompt before approval after token edits.
Integration review P2: programmatic run selection advances context/result generations
too, preventing a pending status for the previous run from rendering under the new ID.
Review hardening applies no-store/byte stability checks to prepared snapshots too.
The terminal restart baseline is copied from the stopped container before startup;
its SHA-256 must still match after readiness, catching startup-time state rewrites.
Execution evidence remains required from the post-merge integration CI; local
workflow contract tests alone do not establish container readiness.
HTTP receipt retries remain idempotent after execution/restart: only an identical
existing receipt can be returned; changed decisions conflict and no execution or
receipt lifecycle mutation occurs during recording.

## 11. Candidate-outcome adaptive ranking

Tracker UI review P2: returned application IDs/cursors remain opaque; browser trim
no longer overrides server Python canonical-whitespace rules. Chromium regression
round-trips a 200-scalar U+FEFF/emoji cursor and renders its application snapshot.

Candidate tracker UI delivered: explicit authenticated page loads, next-page/retry,
text-only application snapshots and token-generation invalidation, without action
controls. Chromium restart acceptance reads the persisted applied/version-2 snapshot
and verifies token edits remove it. Next: richer candidate detail/history views.

HTTP review P2: application collection raw queries now accommodate 200 four-byte
Unicode scalars percent-encoded in a cursor (2400 characters plus query overhead).
Decoded cursor bounds remain 200; restart pagination covers a maximum emoji cursor
and oversized raw/decoded queries fail before storage access.

HTTP tracker collection delivered: GET /v1/candidate/applications authenticates before
query/storage, shares bounded strict pagination parsing and reads request-local owner
snapshots without writable repositories. OpenAPI describes minimal fields and errors.
Next: candidate UI application list; no approval or execution from this collection.

P1 review correction: validate projected scalar fields independently of aggregate
timeline invariants. Every lifecycle status/version is covered after SQLite restart,
including malformed private timeline metadata that the projection must never load.
P2 review correction: writable application schema initialization backfills the
owner/application-ID keyset index. An EXPLAIN QUERY PLAN regression requires indexed
range search without temporary sorting; projection reads remain schema-free.
Scalar lifecycle validation now rejects unreachable status/version combinations using
the domain transition graph. All statuses at version one remain valid, matching the
existing aggregate constructor/repository contract, rather than assuming saved-only
initialization. Restart regressions cover each supported initial status and impossible
long histories without reading timeline children.
Candidate tracker dashboard groundwork delivered: bounded read-only owner-filtered
application pages expose minimal status/job/timestamp fields without loading private
children or mutating storage. Restart, foreign-corruption isolation, strict bounds
and missing-storage regressions cover the projection. Next: authenticated HTTP/UI
application tracker views; no real provider actions are enabled.

P1 recovery isolation: CareerOrchestrator resume/continue entry points now require
the caller's authenticated user_id. Foreign and missing runs fail identically
before lease acquisition, approval persistence, or execution. Existing recovery
callers supply owner identity explicitly; in-memory and SQLite regressions cover
foreign/missing/invalid identity and preserve legitimate owner recovery.

Diagnostic hardening: quoted secret redaction consumes escaped quotes and backslashes
without exposing secret suffixes. Operational bearer parsing accepts repeated spaces
after the scheme while preserving exact credential comparison.
Compatibility guard: configured tokens with leading/trailing spaces retain exact
matching; only an additional comparison permits repeated scheme-separator spaces,
never trimming credential suffixes.
Repeated separator compatibility retains the complete configured-token suffix,
including its leading spaces; only a space-only surplus prefix is discarded.

Operational HTTP hardening: bearer authentication scheme parsing is case-insensitive,
while credential comparison remains case-sensitive and constant-time. Regression
coverage accepts four scheme casings and rejects altered credentials for each.

Recovery hardening: zero-direct-evidence snapshots accept only the exact rounded,
bounded exploration boost emitted by AdaptiveJobRanker (or neutral zero). Negative
or arbitrary zero-evidence adjustments remain invalid. SQLite approval-gate restart
coverage includes unrelated historical employer/attribute outcomes.

Security regression hardening: returned agent messages are redacted before entering
career step state, SQLite run persistence, or durable run summaries. Regression
tests cover both successful and failed agent results and reloaded run state.

Status: **IN PROGRESS**

Goal: move job selection beyond static relevance by learning safely from the
candidate's observed application funnel while keeping decisions explainable.

Acceptance criteria:
- [x] Derive employer outcome evidence from durable candidate-owned applications.
- [x] Treat interviews and offers as stronger evidence than direct rejection.
- [x] Shrink sparse evidence toward neutral and strictly bound its ranking impact.
- [x] Preserve tenant isolation and expose an explanation for every adjustment.
- [x] Cover positive, negative, sparse, historical-funnel, and isolation behavior.
- [x] Feed the adaptive scorer into the durable autonomous-loop discovery phase.
- [x] Extend learning from employer outcomes to role/skill attributes with bias and
  exploration guardrails.

Delivered in the first unit: `AdaptiveJobRanker` composes the existing relevance
ranker with candidate-specific application outcomes. It recognizes an interview even
when the application later ends in rejection, ignores non-outcome states, applies
confidence shrinkage, and caps the adjustment so current relevance remains
authoritative. The autonomous discovery phase now persists the baseline, adjustment,
final score, evidence count, and explanation beside the selected job, preserving the
decision across restart. Tracked applications retain normalized role/requested-skill
attributes, and repeated outcomes transfer safely across employers. Attribute evidence
requires two applications, each application counts once even when multiple attributes
match, the relevance-relative cap still applies, and a small bounded exploration bonus
prevents unseen attributes from being permanently excluded.

Candidate discovery now treats a missing or whitespace-only provider job title as an
unrankable record instead of manufacturing an `Unknown role` application draft. A
valid peer can still reach the durable approval boundary, and no submission occurs
before explicit approval.

Candidate ranking also rejects non-numeric, boolean, non-finite, negative, implausibly
large, and reversed provider salary ranges before the salary tie-breaker runs. A bad
salary record cannot outrank a valid peer or cross the application approval boundary.

Candidate discovery now tolerates malformed pagination metadata without becoming
unbounded: a full 20-item page permits the next bounded discovery page, while a short
page still terminates discovery. This lets valid later-page peers reach approval when
provider counters are unavailable or malformed, without allowing unlimited requests.
Provider page numbers, sizes and totals must also agree with the requested page and
observed row count before they control traversal. Contradictory counters fall back to
the same full-page-only rule; short inconsistent pages cannot trigger extra requests.

The candidate sandbox application tracker now rejects duplicate application IDs and
non-progressing pagination cursors. A malformed backend page cannot trap the operator
in a repeated page or advertise a next cursor that is not its final visible row.

Candidate run pagination hardening: the sandbox accepts sparse owner/phase pages when
their next cursor identifies the final visible run. Strict ordering still rejects
duplicate, replayed, or forged pages, with static and Chromium regression coverage.

Application ordering hardening: application IDs must increase strictly within each
page, and a non-terminal cursor must advance beyond the requested cursor. Terminal
sparse pages retain their established cursor-row compatibility without enabling a loop.
The browser comparator follows the server's Unicode-scalar ordering rather than
JavaScript UTF-16 code-unit ordering, including mixed BMP/supplementary identifiers.
Terminal application pages may repeat the requested cursor row but cannot roll back
below it; non-terminal pages must begin strictly after the requested cursor.
Event detail cannot roll back below the state version of its selected owner-scoped list
snapshot; concurrently newer event detail remains valid and read-only.
Accepted newer event detail advances the selected event version floor; subsequent
detail reads cannot roll back behind the newest observed schedule state.
Run creation responses must contain only a canonical owner-scoped durable run identity
and a known workflow phase before the sandbox selects the new run.
Run-start responses are now validated before rendering and reduced to the allowlisted ID
and phase, with stale start results prevented from replacing newer dashboard output.
Candidate status responses are validated as an exact six-field minimal snapshot before
any result rendering. Unexpected or private backend fields are rejected without entering
the sandbox UI, with static and Chromium regression coverage.
Candidate recovery and decision responses are also exact two-field contracts. Mismatched
run identities, unknown phases, and unexpected private fields fail closed before rendering.
Application detail is bound to the state version selected from the owner-scoped list;
older detail is rejected while concurrently newer detail remains valid and read-only.

Run status detail accepts only the same closed phase vocabulary as the owner-scoped run
list, preventing malformed provider state from being rendered as a trusted workflow phase.

Run status detail also requires terminal flags to agree with complete/failed phases and
rejects terminal state that simultaneously claims a pending human decision.

Run selection retains the owner-scoped list version, validates every minimal status
field, and rejects a later status refresh that rolls back below the selected snapshot.

Application history cannot roll back below the state version of the selected detail
snapshot; a concurrently newer history remains valid and read-only.
Accepted newer application history advances the selected application version floor;
subsequent history reads cannot roll back behind the newest observed timeline.

The selected owner-scoped run version also floors approval prompts, so an older prompt
cannot restore decision controls after the candidate observed a newer run snapshot.
An accepted status refresh invalidates any displayed approval whose version, approval
phase, or waiting state no longer matches the durable run snapshot, preventing stale
decision controls from surviving a concurrent workflow advance.
Decision submission distinguishes a retryable `approval_conflict` from an uncertain
failure, clears the stale prompt in both cases, and requires an explicit fresh prompt
load before another candidate decision.
An `approval_unavailable` decision response is a known workflow transition: the sandbox
clears the obsolete approval and directs the candidate to refresh durable run status.

Candidate recovery guidance: `recovery_unavailable` now preserves the already validated
approval prompt, restores its decision controls, and explains that the pending decision
must be handled through that prompt. Backend exception text remains suppressed. Chromium
covers the exact 409 recovery path.

Candidate recovery conflict guidance: a retryable `approval_conflict` now clears the
stale approval snapshot, keeps decisions disabled, suppresses private backend text and
directs the candidate to refresh durable run status. Unknown recovery failures remain
explicitly uncertain. Chromium covers the conflict and refreshed in-progress status.

An `approval_unavailable` prompt-read response is also a known workflow transition:
the sandbox keeps decision controls disabled, exposes no stale details, and directs the
candidate to refresh durable status rather than retrying a prompt that no longer exists.
Chromium covers the completed-run recovery path.

An `approval_conflict` prompt-read response now has distinct fail-closed guidance: stale
decision state remains cleared, controls stay disabled, backend text is suppressed, and
the candidate is directed to refresh durable status. Chromium covers the conflict and
the refreshed in-progress state.
Next: exact-head CI/review, then continue bounded candidate workflow recovery hardening.


Candidate state-version bounds: candidate approval submissions and authenticated
application, message and interview observations now validate non-negative integral
state versions against the SQLite signed 64-bit maximum before integer conversion. Decimal exponent bombs,
fractional/negative values, non-finite JSON constants and values above the storage
range return sanitized 400 responses without reaching a provider resolver. OpenAPI
publishes the same bound; HTTP regressions cover all three reconciliation routes,
including the maximum accepted value. No provider I/O or durable mutation is added.
Next: finish durable recovery for pending candidate interview actions, including
owner-scoped intent discovery after browser reload and version-bound reconciliation.

Sandbox employer-withdrawal provider primitive (no network): a new SQLite-backed
adapter first verifies the exact application/provider-submission pair in the durable
sandbox submission ledger, then binds one immutable withdrawal operation to it. It
persists attempt/effect ledgers, permits same-intent retry
only after a confirmed no-effect outcome, and reconciles timeout-after-effect from
durable evidence without creating a second effect. Constructor and evidence paths
reject ambient transactions; writer contention fails closed before outcome-plan
consumption. This is deliberately provider-only: the candidate withdrawal action
remains tracker-only until a separately reviewed, explicitly approved runtime
workflow is implemented. Regression coverage includes restart, idempotent replay,
no-effect retry, timeout recovery, intent rebinding, ambient transaction ownership,
busy-writer behavior, missing-submission rejection, and concurrent same-intent calls.
Next: wire this adapter only through a distinct candidate-approved employer
withdrawal operation with owner/version fencing and durable external-action status;
never reinterpret local tracker withdrawal as employer-side completion.
Same-process external-action execution is now serialized by operation ID across
service instances, so a live worker is not mistaken for a crashed `IN_PROGRESS`
action. The lock is intentionally process-local; after restart an `IN_PROGRESS`
operation remains ambiguous and is resolved only from the provider's durable evidence.
The concurrent application-submission regression verifies both callers observe one
terminal success with one provider attempt/effect.


Sandbox withdrawal evidence identity binding: withdrawal reconciliation can now be
scoped to the exact application ID and provider submission ID. Under the SQLite writer
lock, the provider cross-checks immutable intent and effect identities; missing or
mismatched intent and corrupted effect/intent pairs fail closed instead of being
misreported as confirmed absence for another application. Regression coverage proves
present evidence binding, no-effect absence binding, partial-identity rejection, and
corrupt-ledger rejection. Next: wire the adapter through a separately approved,
owner/version-fenced candidate workflow with durable external-action status; retain the
tracker-only withdrawal semantics until that workflow is independently reviewed.

## Candidate-approved sandbox application withdrawal

Delivered a separate authenticated `POST /v1/candidate/application/withdraw-employer`
workflow. It requires an exact schema-versioned body, explicit
`confirm_employer_withdrawal: true`, and the current application state version.
The provider submission ID is never accepted from the client: the runtime resolves
it from the candidate-owned application's linked, successful
`application.submit` external-action record.

The service derives one stable owner/application withdrawal operation ID, persists
an `application.withdraw` external-action intent, and invokes only
`SQLiteSandboxApplicationWithdrawalProvider`. Reconciliation supplies both expected
application and provider-submission identities; the provider verifies them against
the immutable intent and effect under its SQLite writer lock. The application
transitions to `WITHDRAWN` only after matching provider evidence is confirmed and
the repository state-version update succeeds.

A definite `NO_EFFECT` remains failed until a second explicit candidate request;
that request verifies the exact intent identity before reopening the same operation.
Interrupted and timeout outcomes are reconciled from the durable provider ledger.
Recent `IN_PROGRESS` operations are protected by a five-minute grace period, and
provider evidence contention, rebinding, or mismatch fails closed. Owner filtering
happens before private application children are decoded.

Regression coverage exercises the authenticated runtime route, one-effect success,
explicit no-effect retry, timeout-after-effect reconciliation, idempotent replay,
foreign-owner isolation with corrupted private child data, missing prior submission,
stale versions, strict body validation, and a rebound-intent retry. This is a
SQLite sandbox simulation only; it does not contact an employer or claim a
real-world withdrawal.

Next: add the candidate dashboard's separate employer-withdrawal confirmation and
status presentation, preserving the existing tracker-only withdrawal as a distinct
action. Then verify browser restart/reload behavior against the same durable
operation and provider evidence.

Candidate dashboard employer-side withdrawal: the application detail view now
offers a distinct sandbox-only employer-withdrawal action for applied,
interview, and offer applications. The candidate must explicitly check the
confirmation and submit the exact displayed application state version. A newer
version observed in history invalidates the earlier checkbox attestation until the
detail is reloaded. The UI accepts only a strict provider-confirmed withdrawn response
at version + 1,
refreshes the tracker, and clears controls after conflicts or uncertain results
without automatic retry. A Chromium acceptance proves the one-effect path and
terminal tracker state after a fresh runtime/browser restart. The existing
tracker-only withdrawal remains a separate local action.
Candidate dashboard employer-withdrawal recovery after restart: a Chromium
acceptance now exercises three independent runtime/browser sessions over the same
temporary SQLite database. The first candidate approval receives confirmed NO_EFFECT;
the UI clears the stale view and does not retry. After a fresh read and explicit second
approval, the sandbox provider commits TIMEOUT_AFTER_EFFECT. An injected SQLite trigger
rejects the local tracker transition, leaving one durable provider effect and a
succeeded operation while the tracker remains at its source version. After removing the
trigger and restarting again, a fresh explicit candidate confirmation reuses the
succeeded operation and exact provider evidence without a third provider attempt or
replay, then advances the tracker exactly once to withdrawn at version + 1. ADR 0075
records the acceptance boundary. This remains a no-network same-process sandbox test,
not a separate-process or power-loss claim.
Next: prove the same explicit no-effect retry-after-restart boundary for candidate
mailbox delivery, including a fresh browser attestation and exactly one final delivery.

## Candidate employer-withdrawal recovery inbox

Added authenticated read-only `GET /v1/candidate/withdrawal-recoveries` and a
candidate dashboard panel for employer-withdrawal operations whose owned application
is still in an eligible source state. The projection reads one SQLite snapshot,
filters the application owner and status in indexed SQL before deriving stable
owner/application operation IDs, and loads only those exact operation rows. It
validates action type, immutable application/submission intent, operation status,
successful result binding, the unique linked successful application submission,
and equality of its provider submission ID to the withdrawal intent. Provider IDs,
operation IDs, errors and private payloads are never returned. Each request scans at most 250
owned eligible applications; sparse pages may advance the cursor past rows with no
withdrawal intent, keeping the scan bounded without hiding later pending operations.

Selecting an item only reloads the owned application detail and clears any prior
approval attestation. The candidate must inspect the current application version and
explicitly approve again. The existing withdrawal service independently revalidates
the provider ledger before changing the application; inbox discovery itself performs
no provider call, retry, or mutation. Chromium acceptance covers a succeeded provider
operation with a failed tracker write, browser/runtime restart, read-only discovery,
fresh approval, exactly one sandbox effect, and removal from the inbox after the
tracker reaches withdrawn.

Next: prove inbox reads during a live separate-process withdrawal claim and verify
that listing never blocks or changes the provider attempt/effect ledger.


## Bounded candidate employer-withdrawal recovery scan

The owner-scoped withdrawal recovery projection now uses one globally ordered
keyset query for all eligible application states. A partial index on
`(user_id, application_id)` contains only `applied`, `interview` and `offer`
rows, so the single `LIMIT 251` query bounds the database candidate set across
all three states and preserves application-ID ordering without a temporary sort.
The previous per-status query applied the 251-row cap independently three times,
allowing up to 753 candidate rows to be materialized before the global slice.
Regression coverage checks the selected partial index, absence of a temporary
ORDER BY B-tree, one candidate query, and the 250-row sparse-page cursor boundary.

Next: prove keyset pagination remains monotonic when eligible applications change
state between page requests, without skipping a still-eligible row or repeating an
already returned application.


## Consistent employer-withdrawal recovery pagination

Recovery cursors now bind the authenticated owner, the last scanned application ID
and a per-owner collection revision. SQLite triggers advance that revision in the
same transaction as changes to owned applications, submission links, and submit/
withdraw external-action records. A later page rejects a stale revision with a
sanitized 409 instead of silently skipping a newly eligible older application or
mixing pages from different collection states. Other owners' mutations do not
invalidate the current candidate's cursor. The dashboard discards a stale cursor
and requires a first-page reload; it never retries a provider action. Valid
foreign-owner mutations remain isolated; malformed or unbound submit/withdraw rows
conservatively invalidate all existing owner cursors because their owner cannot be
proven. Regression
coverage includes an older saved application becoming eligible after page one,
withdrawal-operation status changes, foreign-owner isolation, HTTP 409 behavior,
and Chromium recovery-inbox reload.
Next: extend this snapshot-cursor contract to other candidate collections only
where their mutation semantics require it.


## Concurrent candidate schema initialization

The per-owner recovery-revision trigger installer now acquires SQLite's writer
reservation before reading the schema catalog or backfilling owner revisions.
This prevents concurrent request-local repository constructors from holding
competing read locks and then deadlocking while upgrading to trigger-installation
writes. A SQL-trace regression requires `BEGIN IMMEDIATE` before the catalog
read; the existing duplicate candidate-withdrawal HTTP race also asserts one
successful approval, one sanitized conflict, and exactly one provider effect.
Next: exact-head CI and independent code/security review for the revision-bound
recovery cursor change.


## Employer-withdrawal recovery revision mutation matrix

The owner-bound recovery cursor now has regression coverage for every source-table mutation family that can change the candidate projection: application owner transfer and deletion; submission-link deletion and rebinding; successful submission-operation mutation; withdrawal-operation deletion; and malformed/unbound withdrawal-operation insertion. Owner transfers invalidate both the old and new owner cursors. Attributable mutations remain owner-scoped; an unbound operation conservatively invalidates all existing cursors because its owner cannot be established. The tests also preserve the existing foreign-owner non-invalidation and stale-cursor first-page reload contracts.

ADR 0081 records the mutation matrix. Discovery remains read-only and provider-free; no provider retry or application mutation is added.

Next: exact-head full CI and independent code/security review for the mutation-matrix follow-up, then extend the same approach only to other candidate collections whose projection spans multiple mutable tables.
