# ADR 0137: Candidate interview inbox temporal integrity

- Status: Proposed
- Date: 2026-12-02

## Context

The owner-scoped interview-action inbox is read-only, but it renders schedule
summaries that candidates use to decide which durable workflow to reopen. The
existing closed JSON schema bounded string lengths and field sets without
proving that persisted dates, local wall times, IANA zones, or explicit offsets
described a real appointment. A corrupt but syntactically valid row could
therefore be displayed as a plausible interview action.

The inherited CI workflow also used the default pull-request checkout, which
can test GitHub's synthetic merge ref instead of the immutable reviewed source
commit. Coverage evidence must identify the exact PR head.

## Decision

- Validate ISO calendar dates and canonical seconds-precision local wall times.
- Resolve every persisted timezone through Python `zoneinfo.ZoneInfo`; the
  candidate Docker image installs `tzdata` and verifies a representative IANA
  zone during image build.
- Round-trip both DST folds through UTC: reject nonexistent spring-forward
  wall times, accept ambiguous approval times when an explicit stored offset
  selects either real occurrence, and reject ambiguous reconciliation times
  because those summaries do not carry an offset.
- Convert out-of-range datetime failures into sanitized invalid-state errors.
- For approval rows, require start/end offsets to match the IANA zone and
  require all optional end fields together; when present, the end instant must
  be strictly later than the start.
- Apply date/time/zone validation to reconciliation summaries even though they
  do not expose an offset; reject ambiguous local times there because no stored
  offset is available to identify the intended fold.
- Independently validate calendar date, wall-time syntax and IANA zone in the
  browser before rendering an inbox item.
- Check out `github.event.pull_request.head.sha || github.sha` in the CI test
  job before pytest and both coverage gates; build the candidate container from
  that exact PR head after the independent coverage gate.

## Consequences

Corrupt or impossible persisted schedule summaries fail closed rather than
appearing in the candidate inbox. Valid ambiguous local times remain supported
without losing the selected occurrence. CI test and coverage evidence is tied
to the exact reviewed source commit.

## Safety

Tests use synthetic candidate/run/event identifiers, temporary SQLite,
loopback WSGI and Chromium. No production credentials, live calendar providers,
real calendar changes, applications, or outbound messages are used.
