"""Dependency-free candidate sandbox UI for the authenticated approval API."""

from __future__ import annotations


def candidate_sandbox_html() -> bytes:
    """Return the static sandbox client without embedding credentials or state."""
    return _HTML.encode("utf-8")


_HTML = r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>CareerAgentAI candidate sandbox</title>
  <style>
    :root { color-scheme: light dark; font: 16px/1.45 system-ui, sans-serif; }
    body { box-sizing: border-box; width: 100%; margin: auto; max-width: 58rem; padding: 2rem 1rem 5rem; overflow-wrap: anywhere; }
    fieldset { min-width: 0; border: 1px solid #8888; border-radius: .6rem; margin: 1rem 0; padding: 1rem; }
    pre { max-width: 100%; white-space: pre-wrap; overflow-wrap: anywhere; }
    label { display: block; margin: .7rem 0; }
    input, textarea, button { box-sizing: border-box; font: inherit; padding: .55rem; width: 100%; }
    textarea { min-height: 7rem; }
    button { cursor: pointer; margin-top: .45rem; }
    .attestation input { width: auto; }
    .actions { display: grid; gap: .6rem; grid-template-columns: repeat(2, minmax(0, 1fr)); }
    @media (max-width: 32rem) { .actions { grid-template-columns: 1fr; } }
    .muted { opacity: .75; }
    .visually-hidden { height: 1px; margin: -1px; overflow: hidden; padding: 0; position: absolute; width: 1px; clip: rect(0 0 0 0); clip-path: inset(50%); white-space: nowrap; }
    nav { display: flex; flex-wrap: wrap; gap: .6rem 1rem; margin: 1rem 0; }
    .skip-link { left: 1rem; position: absolute; top: -5rem; }
    .skip-link:focus { top: 1rem; }
    :focus-visible { outline: 3px solid Highlight; outline-offset: 3px; }
    [tabindex="-1"] { scroll-margin-top: 1rem; }
    #result { border-radius: .6rem; min-height: 5rem; overflow: auto; padding: 1rem; white-space: pre-wrap; }
  </style>
</head>
<body>
  <a class="skip-link" href="#dashboard-content">Skip to dashboard content</a>
  <h1 id="candidate-top" tabindex="-1">Candidate sandbox</h1>
  <p class="muted">No real application, message, or calendar action is sent. The bearer token stays in this tab's memory.</p>
  <nav aria-label="Candidate dashboard">
    <a href="#start-panel">Start run</a>
    <a href="#inspect-panel">Inspect runs</a>
    <a href="#decision-panel">Pending decision</a>
    <a href="#overview-title">Run overview</a>
    <a href="#applications-title">My applications</a>
    <a href="#schedule-title">Interviews and events</a>
    <a href="#communications-title">Messages</a>
  </nav>
  <main id="dashboard-content" tabindex="-1">
  <label>Bearer token <input id="token" type="password" autocomplete="off" required></label>
  <button id="clear-session" type="button">Clear this tab's session</button>
  <p class="muted">Clears credentials, profile and displayed data locally. It does not revoke a token or cancel work already accepted by the server.</p>
  <fieldset id="start-panel" tabindex="-1" aria-busy="false">
    <legend>Start a sandbox run</legend>
    <label>Run ID <input id="start-run-id" value="candidate-demo-1" required></label>
    <label>Job keywords <input id="keyword" required></label>
    <label>Location <input id="location"></label>
    <label>Candidate profile <textarea id="profile" required></textarea></label>
    <button id="start" type="button">Start run</button>
  </fieldset>
  <fieldset id="inspect-panel" tabindex="-1">
    <legend>Inspect and continue</legend>
    <label for="run-phase">Phase</label>
    <select id="run-phase">
      <option value="">All phases</option>
      <option value="search">Search</option><option value="decision">Decision</option>
      <option value="resume">Resume</option><option value="application_prepare">Application prepare</option>
      <option value="application_approval">Application approval</option><option value="application_submit">Application submit</option>
      <option value="application_reconciliation">Application reconciliation</option><option value="message_prepare">Message prepare</option>
      <option value="message_approval">Message approval</option><option value="message_send">Message send</option>
      <option value="message_reconciliation">Message reconciliation</option><option value="track">Track</option>
      <option value="interview_coordination">Interview coordination</option><option value="interview_approval">Interview approval</option>
      <option value="interview_accept">Interview accept</option><option value="interview_reconciliation">Interview reconciliation</option>
      <option value="complete">Complete</option><option value="failed">Failed</option>
    </select>
    <button id="list-runs" type="button">Load my runs</button>
    <ul id="owned-runs" aria-label="My runs" aria-busy="false"></ul>
    <p id="list-state" role="status"></p>
    <button id="next-runs" type="button" disabled>Next page</button>
    <label>Durable run ID <input id="run-id" required></label>
    <div class="actions">
      <button id="status" type="button">Refresh status</button>
      <button id="prompt" type="button">Load approval prompt</button>
      <button id="continue" type="button">Continue recovery</button>
    </div>
  </fieldset>
  <fieldset id="decision-panel" tabindex="-1">
    <legend>Pending candidate decision</legend>
    <p id="action-title">Load a prompt before deciding.</p>
    <pre id="action-details"></pre>
    <div class="actions">
      <button id="approve" type="button" disabled>Approve displayed action</button>
      <button id="decline" type="button" disabled>Decline displayed action</button>
    </div>
  </fieldset>
  <fieldset id="reconciliation-panel" tabindex="-1" aria-busy="false">
    <legend>Application submission reconciliation</legend>
    <p id="reconciliation-state" role="status">Refresh a run in application reconciliation before recording independently verified provider evidence.</p>
    <label>Provider submission ID
      <input id="provider-submission-id" autocomplete="off" maxlength="1000" disabled>
    </label>
    <label class="attestation"><input id="application-reconciliation-verified" type="checkbox" disabled> I independently verified this provider outcome for the displayed run version.</label>
    <div class="actions">
      <button id="confirm-submitted" type="button" disabled>Confirm provider submission</button>
      <button id="confirm-not-submitted" type="button" disabled>Confirm no provider submission</button>
    </div>
    <p class="muted">Use only independently verified provider evidence. This action never performs a blind retry.</p>
  </fieldset>
  <fieldset id="message-reconciliation-panel" tabindex="-1" aria-busy="false">
    <legend>Message delivery reconciliation</legend>
    <p id="message-reconciliation-state" role="status">Refresh a run in message reconciliation before recording the independently verified delivery outcome.</p>
    <label class="attestation"><input id="message-reconciliation-verified" type="checkbox" disabled> I independently verified this delivery outcome for the displayed run version.</label>
    <div class="actions">
      <button id="confirm-delivered" type="button" disabled>Confirm message delivered</button>
      <button id="confirm-not-delivered" type="button" disabled>Confirm no message delivery</button>
    </div>
    <p class="muted">Verify the provider outcome outside this sandbox. This action records evidence and never performs a blind retry.</p>
  </fieldset>
  <fieldset id="interview-reconciliation-panel" tabindex="-1" aria-busy="false">
    <legend>Interview calendar reconciliation</legend>
    <p id="interview-reconciliation-state" role="status">Refresh a run in interview reconciliation before recording independently verified calendar evidence.</p>
    <label>Provider event ID
      <input id="provider-event-id" autocomplete="off" maxlength="1000" disabled>
    </label>
    <label class="attestation"><input id="interview-reconciliation-verified" type="checkbox" disabled> I independently verified this calendar outcome for the displayed run version.</label>
    <div class="actions">
      <button id="confirm-calendar-completed" type="button" disabled>Confirm calendar action</button>
      <button id="confirm-calendar-not-completed" type="button" disabled>Confirm no calendar action</button>
    </div>
    <p class="muted">Use only independently verified calendar-provider evidence. This action never modifies a real calendar or performs a blind retry.</p>
  </fieldset>
  <section aria-labelledby="overview-title">
    <h2 id="overview-title" tabindex="-1">Run overview</h2>
    <p id="run-overview" role="status" aria-live="polite">Refresh status to load a snapshot.</p>
    <p class="muted">A snapshot never authorizes an action. Inspect the current approval prompt before deciding.</p>
  </section>
  <section aria-labelledby="applications-title">
    <h2 id="applications-title" tabindex="-1">My applications</h2>
    <label for="application-status">Status</label>
    <select id="application-status">
      <option value="">All statuses</option>
      <option value="saved">Saved</option>
      <option value="applied">Applied</option>
      <option value="interview">Interview</option>
      <option value="offer">Offer</option>
      <option value="rejected">Rejected</option>
      <option value="withdrawn">Withdrawn</option>
    </select>
    <button id="list-applications" type="button">Load my applications</button>
    <ul id="owned-applications" aria-label="My applications" aria-busy="false"></ul>
    <p id="applications-state" role="status"></p>
    <button id="next-applications" type="button" disabled>Next application page</button>
    <h3 id="application-detail-title">Application detail</h3>
    <p id="application-detail-state" role="status"></p>
    <pre id="application-detail" role="region" aria-labelledby="application-detail-title" aria-busy="false"></pre>
    <button id="load-application-history" type="button" disabled>Load application history</button>
    <p id="application-history-state" role="status"></p>
    <h3 id="application-history-title" class="visually-hidden">Application history</h3>
    <pre id="application-history" role="region" aria-labelledby="application-history-title" aria-busy="false"></pre>
    <p class="muted">Read-only tracker snapshots; this list cannot approve or submit applications.</p>
  </section>
  <section aria-labelledby="schedule-title">
    <h2 id="schedule-title" tabindex="-1">My interviews and events</h2>
    <label for="event-status">Status</label>
    <select id="event-status">
      <option value="">All statuses</option>
      <option value="proposed">Proposed</option><option value="accepted">Accepted</option>
      <option value="declined">Declined</option><option value="reschedule_requested">Reschedule requested</option>
      <option value="cancelled">Cancelled</option>
    </select>
    <button id="list-events" type="button">Load my events</button>
    <ul id="owned-events" aria-label="My events" aria-busy="false"></ul>
    <p id="events-state" role="status"></p>
    <button id="next-events" type="button" disabled>Next event page</button>
    <h3 id="event-detail-title">Event detail</h3>
    <p id="event-detail-state" role="status"></p>
    <pre id="event-detail" role="region" aria-labelledby="event-detail-title" aria-busy="false"></pre>
    <p class="muted">Read-only schedule. No accept, decline, reschedule or calendar actions.</p>
    <fieldset id="schedule-actions-panel" tabindex="-1" aria-busy="false">
      <legend>Pending calendar action recovery</legend>
      <p class="muted">Inspect active or ambiguous candidate-approved calendar actions after a browser/runtime restart. Discovery is read-only: it does not call a provider, retry an action, or change a calendar.</p>
      <button id="list-schedule-actions" type="button">Load pending calendar actions</button>
      <ul id="owned-schedule-actions" aria-label="Pending calendar actions" aria-busy="false"></ul>
      <p id="schedule-actions-state" role="status"></p>
      <button id="next-schedule-actions" type="button" disabled>Next action page</button>
      <h3 id="schedule-action-detail-title">Selected action</h3>
      <p id="schedule-action-detail-state" role="status">Select an action to inspect its exact event and target slot.</p>
      <pre id="schedule-action-detail" role="region" aria-labelledby="schedule-action-detail-title" aria-busy="false"></pre>
      <fieldset id="schedule-action-reconciliation-panel" hidden aria-busy="false">
        <legend>Verify a pending calendar action</legend>
        <p id="schedule-action-reconciliation-state" role="status">
          Select an action awaiting reconciliation to inspect its exact event and target.
        </p>
        <label class="attestation">
          <input id="schedule-action-reconcile-confirm" type="checkbox" disabled>
          I reviewed the exact event and target above and confirm that this calendar action completed.
          The server must independently verify the sandbox provider evidence.
        </label>
        <button id="confirm-reschedule-completed" type="button" disabled>
          Confirm calendar action completed
        </button>
        <p class="muted">
          This records a positive, version-bound reconciliation only. It never retries or
          sends a calendar action. Missing, absent, or inconclusive provider evidence leaves
          the operation pending.
        </p>
      </fieldset>
    </fieldset>
  </section>
  <section aria-labelledby="communications-title">
    <h2 id="communications-title" tabindex="-1">Messages and reply drafts</h2>
    <p class="muted">No-network sandbox only. Import synthetic inbound messages, inspect your owned messages, and approve an exact reply preview. This page never reads a real inbox or sends a message.</p>
    <fieldset id="communication-import-panel" tabindex="-1" aria-busy="false">
      <legend>Import a synthetic inbound message</legend>
      <label>Message ID <input id="communication-message-id" maxlength="200" required></label>
      <label>Thread ID <input id="communication-thread-id" maxlength="200" required></label>
      <label>Sender <input id="communication-sender" maxlength="200" required></label>
      <label>Subject <input id="communication-subject" maxlength="500" required></label>
      <label>Message body <textarea id="communication-body" maxlength="100000" required></textarea></label>
      <p class="muted">The recipient is assigned from the authenticated candidate identity. It cannot be supplied by this form.</p>
      <button id="import-message" type="button">Import synthetic message</button>
      <p id="communication-import-state" role="status"></p>
    </fieldset>
    <fieldset id="communication-inbox-panel" tabindex="-1" aria-busy="false">
      <legend>My messages</legend>
      <button id="list-messages" type="button">Load my messages</button>
      <ul id="owned-messages" aria-label="My messages" aria-busy="false"></ul>
      <p id="messages-state" role="status"></p>
      <button id="next-messages" type="button" disabled>Next message page</button>
    </fieldset>
    <fieldset id="reply-compose-panel" tabindex="-1" aria-busy="false">
      <legend>Compose a reply draft</legend>
      <p id="selected-parent-state" role="status">Select an owned inbound message before composing a reply.</p>
      <label>New reply ID <input id="reply-id" maxlength="200" required></label>
      <label>Reply subject <input id="reply-subject" maxlength="500" required></label>
      <label>Reply body <textarea id="reply-body" maxlength="100000" required></textarea></label>
      <button id="create-reply-draft" type="button" disabled>Create draft and preview</button>
      <p id="reply-draft-state" role="status"></p>
      <p class="muted">A saved draft ID is immutable. If you need different text, create a new reply ID and preview.</p>
    </fieldset>
    <fieldset id="reply-preview-panel" tabindex="-1" aria-busy="false">
      <legend>Exact parent and reply preview</legend>
      <label>Existing reply ID <input id="load-reply-id" maxlength="200"></label>
      <button id="load-reply-preview" type="button">Load saved preview</button>
      <h3 id="reply-parent-title">Parent message</h3>
      <pre id="reply-parent-preview" role="region" aria-labelledby="reply-parent-title"></pre>
      <h3 id="reply-body-title">Reply draft</h3>
      <pre id="reply-body-preview" role="region" aria-labelledby="reply-body-title"></pre>
      <p id="reply-preview-state" role="status">Load a saved preview or create a new draft.</p>
      <label class="attestation"><input id="reply-approval-confirm" type="checkbox" disabled> I reviewed the exact parent and reply shown above.</label>
      <button id="approve-reply-preview" type="button" disabled>Record approval for this exact reply</button>
      <p class="muted">Approval creates a version-bound receipt only. It does not create a provider intent, attempt or delivery. Execution is a separate step and requires a second explicit confirmation.</p>
      <div id="reply-execution-panel" hidden>
        <h3 id="reply-execution-title">Sandbox reply delivery</h3>
        <p id="reply-execution-state" role="status">Approve the exact reply before executing it in the no-network sandbox.</p>
        <label class="attestation"><input id="reply-send-confirm" type="checkbox" disabled> I explicitly confirm sending this exact approved reply through the no-network sandbox provider.</label>
        <button id="execute-reply" type="button" disabled>Execute approved reply in sandbox</button>
        <button id="refresh-reply-execution" type="button" disabled>Refresh execution status</button>
        <label class="attestation"><input id="reply-reconcile-confirm" type="checkbox" disabled> I reviewed the provider evidence for this exact reply operation.</label>
        <div class="actions">
          <button id="confirm-reply-delivered" type="button" disabled>Confirm provider evidence: delivered</button>
          <button id="confirm-reply-not-delivered" type="button" disabled>Confirm provider evidence: no delivery</button>
        </div>
        <p class="muted">Ambiguous outcomes remain blocked until provider evidence is checked. A confirmed no-effect result resets approval and requires a fresh approval before retry. These controls use only the local no-network sandbox provider.</p>
      </div>
    </fieldset>
  </section>
  <h2 id="result-title">Result</h2>
  <pre id="result" role="region" aria-labelledby="result-title" aria-live="polite">Ready.</pre>
  <a href="#candidate-top">Back to dashboard navigation</a>
  </main>
  <script>
    'use strict';
    let approvalPrompt = null;
    let decisionInFlight = false;
    let activePromptLoadGeneration = null;
    let promptInFlight = false;
    let recoveryInFlight = false;
    let startInFlight = false;
    let statusInFlight = false;
    let reconciliationInFlight = false;
    let reconciliationAvailable = false;
    let reconciliationVersion = null;
    let messageReconciliationAvailable = false;
    let messageReconciliationVersion = null;
    let interviewReconciliationAvailable = false;
    let interviewReconciliationVersion = null;
    let latestStartRequest = 0;
    let approvalPromptGeneration = 0;
    let latestResultRequest = 0;
    let inputContextGeneration = 0;
    let listGeneration = 0;
    let nextRunCursor = null;
    let selectedRunVersion = null;
    const byId = (id) => document.getElementById(id);
    const pageSummary = (count, singular, plural, hasMore, instruction = '') =>
      count + ' ' + (count === 1 ? singular : plural) + ' on this page. ' +
      (hasMore ? 'More available.' : 'End of list.') + (instruction ? ' ' + instruction : '');
    let eventsGeneration = 0;
    let eventDetailGeneration = 0;
    let eventDetailTrigger = null;
    let nextEventCursor = null;
    let selectedEventId = null;
    let selectedEventVersion = null;
    const eventId = value => typeof value === 'string' && /^[A-Za-z0-9][A-Za-z0-9._:@+-]{0,199}$/.test(value);
    const calendarDate = value => {
      if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
      const [year, month, day] = value.split('-').map(Number);
      const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0);
      const days = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
      return year >= 1 && month >= 1 && month <= 12 && day >= 1 && day <= days[month - 1];
    };
    const localTime = value => typeof value === 'string' &&
      /^(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(\.\d{6})?$/.test(value);
    const utcOffset = value => typeof value === 'string' &&
      /^[+-](?:[01]\d|2[0-3]):[0-5]\d(:[0-5]\d)?$/.test(value);
    const timezoneName = value => {
      if (typeof value !== 'string' || !value || /^[+-]/.test(value)) return false;
      try { new Intl.DateTimeFormat('en-GB', {timeZone: value}); } catch (error) { return false; }
      return true;
    };
    const localEpoch = (day, clock, zoneOffset) => {
      const [year, month, dayOfMonth] = day.split('-').map(Number);
      const [wholeTime, fraction = '000000'] = clock.split('.');
      const utc = new Date(0);
      utc.setUTCFullYear(year, month - 1, dayOfMonth);
      utc.setUTCHours(...wholeTime.split(':').map(Number), 0);
      const [hours, minutes, seconds = 0] = zoneOffset.slice(1).split(':').map(Number);
      const offsetSeconds = (hours * 3600 + minutes * 60 + seconds) * (zoneOffset[0] === '-' ? -1 : 1);
      return BigInt(utc.getTime()) * 1000n + BigInt(fraction) - BigInt(offsetSeconds) * 1000000n;
    };
    const timezoneMatches = (zoneName, micros, day, clock) => {
      const zone = new Intl.DateTimeFormat('en-GB-u-ca-iso8601-nu-latn', {
        timeZone: zoneName, year: 'numeric', month: '2-digit', day: '2-digit',
        hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23'});
      const remainder = ((micros % 1000000n) + 1000000n) % 1000000n;
      const wholeSecond = new Date(Number((micros - remainder) / 1000n));
      const parts = Object.fromEntries(zone.formatToParts(wholeSecond).map(part => [part.type, part.value]));
      return [parts.year.padStart(4, '0'), parts.month, parts.day].join('-') === day &&
        [parts.hour, parts.minute, parts.second].join(':') === clock.split('.')[0];
    };
    const eventFields = ['event_id', 'employer_name', 'event_type', 'location', 'status', 'state_version',
      'start_at', 'end_at', 'local_date', 'local_start_time', 'local_end_date', 'local_end_time',
      'timezone_name', 'utc_offset', 'end_utc_offset'];
    function eventSnapshot(item) {
      const text = (value, max) => typeof value === 'string' && value.length > 0 && Array.from(value).length <= max;
      const instant = value => {
        if (!text(value, 40)) return false;
        const match = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2}(?:\.\d{6})?)([+-]\d{2}:\d{2}(?::\d{2})?)$/.exec(value);
        return !!match && match[0] === value && calendarDate(match[1]) &&
          localTime(match[2]) && utcOffset(match[3]);
      };
      const instantEpoch = value => {
        const match = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2}(?:\.\d{6})?)([+-].+)$/.exec(value);
        return localEpoch(match[1], match[2], match[3]);
      };
      if (!item || !eventId(item.event_id) || !text(item.employer_name, 500) || !text(item.location, 2000) ||
          !['interview', 'trial_day', 'phone_call', 'video_call', 'other'].includes(item.event_type) ||
          !['proposed', 'accepted', 'declined', 'reschedule_requested', 'cancelled'].includes(item.status) ||
          !Number.isSafeInteger(item.state_version) || item.state_version < 1 || !instant(item.start_at) ||
          !calendarDate(item.local_date) || !localTime(item.local_start_time) ||
          !text(item.timezone_name, 200) || !utcOffset(item.utc_offset) ||
          !(item.end_at === null ? [item.local_end_date, item.local_end_time, item.end_utc_offset].every(value => value === null) :
            instant(item.end_at) &&
            calendarDate(item.local_end_date) && localTime(item.local_end_time) && utcOffset(item.end_utc_offset))) {
        throw new Error('Invalid event snapshot.');
      }
      const start = instantEpoch(item.start_at);
      if (localEpoch(item.local_date, item.local_start_time, item.utc_offset) !== start ||
          (item.end_at !== null && (instantEpoch(item.end_at) <= start ||
            localEpoch(item.local_end_date, item.local_end_time, item.end_utc_offset) !== instantEpoch(item.end_at)))) {
        throw new Error('Inconsistent event timestamps.');
      }
      // Browser and server timezone databases may differ historically. Fail closed
      // on disagreement instead of displaying an unverified zone label.
      if (/^[+-]/.test(item.timezone_name)) throw new Error('Invalid event timezone.');
      if (!timezoneMatches(item.timezone_name, start, item.local_date, item.local_start_time) ||
          (item.end_at !== null && !timezoneMatches(item.timezone_name, instantEpoch(item.end_at),
            item.local_end_date, item.local_end_time))) {
        throw new Error('Event timezone data does not match this browser.');
      }
      return Object.fromEntries(eventFields.map(key => [key, item[key]]));
    }
    let eventVersionFloorId = null;
    let eventVersionFloor = null;
    function clearEventDetail() {
      if (eventDetailTrigger && eventDetailTrigger.isConnected) eventDetailTrigger.disabled = false;
      eventDetailTrigger = null;
      eventDetailGeneration += 1;
      byId('event-detail').setAttribute('aria-busy', 'false');
      byId('event-detail').textContent = '';
      byId('event-detail-state').textContent = '';
    }
    function clearEvents() {
      clearEventDetail(); eventsGeneration += 1; nextEventCursor = null;
      selectedEventId = null; selectedEventVersion = null;
      eventVersionFloorId = null; eventVersionFloor = null;
      byId('list-events').disabled = false;
      byId('owned-events').setAttribute('aria-busy', 'false');
      byId('owned-events').replaceChildren(); byId('events-state').textContent = '';
      byId('next-events').disabled = true;
    }
    async function loadEventDetail(identifier, minimumVersion, trigger) {
      const versionFloor = eventVersionFloorId === identifier && eventVersionFloor !== null
        ? Math.max(minimumVersion, eventVersionFloor) : minimumVersion;
      clearEventDetail();
      const generation = eventDetailGeneration;
      eventDetailTrigger = trigger;
      trigger.disabled = true;
      byId('event-detail').setAttribute('aria-busy', 'true');
      byId('event-detail-state').textContent = 'Loading event…';
      try {
        const detail = await call('/v1/candidate/schedule-event?event_id=' + encodeURIComponent(identifier), {},
          'Event detail request failed.', true);
        if (generation !== eventDetailGeneration) return;
        if (!detail || detail.schema_version !== 1 || !detail.event || detail.event.event_id !== identifier) throw new Error('Invalid event detail.');
        const snapshot = eventSnapshot(detail.event);
        if (snapshot.state_version < versionFloor) throw new Error('Stale event detail.');
        selectedEventId = identifier;
        selectedEventVersion = snapshot.state_version;
        eventVersionFloorId = identifier;
        eventVersionFloor = snapshot.state_version;
        byId('event-detail').textContent = JSON.stringify(snapshot, null, 2);
        byId('event-detail-state').textContent = 'Read-only event detail.';
      } catch (error) {
        if (generation === eventDetailGeneration) {
          clearEventDetail(); byId('event-detail-state').textContent = 'Select the event again to retry.';
        }
        throw error;
      } finally {
        if (generation === eventDetailGeneration) {
          if (eventDetailTrigger && eventDetailTrigger.isConnected) eventDetailTrigger.disabled = false;
          eventDetailTrigger = null;
          byId('event-detail').setAttribute('aria-busy', 'false');
        }
      }
    }
    async function loadEvents(after = null) {
      clearEvents();
      const generation = eventsGeneration;
      const selectedStatus = byId('event-status').value;
      byId('list-events').disabled = true;
      byId('owned-events').setAttribute('aria-busy', 'true');
      byId('events-state').textContent = 'Loading events…';
      try {
        const page = await call('/v1/candidate/schedule-events?limit=25' +
          (selectedStatus === '' ? '' : '&status=' + encodeURIComponent(selectedStatus)) +
          (after === null ? '' : '&after=' + encodeURIComponent(after)), {},
          'Schedule events request failed.', true);
        if (generation !== eventsGeneration) return;
        if (!page || page.schema_version !== 1 || !Array.isArray(page.items) || page.items.length > 25 ||
            !(page.next_after === null || eventId(page.next_after))) throw new Error('Invalid event page.');
        const items = page.items.map(eventSnapshot);
        if (!items.every(item => selectedStatus === '' || item.status === selectedStatus)) throw new Error('Invalid event status filter.');
        if (!items.every((item, index) => item.event_id > (index ? items[index - 1].event_id : (after || ''))) ||
            (page.next_after !== null && page.next_after !== items.at(-1).event_id)) throw new Error('Invalid event cursor.');
        for (const [index, item] of items.entries()) {
          const row = document.createElement('li');
          row.textContent = item.employer_name + ' — ' + item.event_type + ' — ' + item.status + ' — ' +
            item.local_date + ' ' + item.local_start_time + ' ' + item.utc_offset + ' (' + item.timezone_name + ')';
          const button = document.createElement('button');
          button.type = 'button'; button.textContent = 'View event';
          button.setAttribute('aria-label', 'View event ' + (index + 1) + ': ' + item.event_id);
          button.addEventListener('click', () => {
            if (generation === eventsGeneration) guarded(
              () => loadEventDetail(item.event_id, item.state_version, button), true);
          });
          row.append(button); byId('owned-events').append(row);
        }
        nextEventCursor = page.next_after; byId('next-events').disabled = nextEventCursor === null;
        byId('events-state').textContent = pageSummary(
          items.length, 'event', 'events', nextEventCursor !== null, 'Read-only snapshots.');
      } catch (error) {
        if (generation === eventsGeneration) {
          clearEvents(); nextEventCursor = after; byId('next-events').disabled = after === null;
          byId('events-state').textContent = 'Load or retry the event page.';
        }
        throw error;
      } finally {
        if (generation === eventsGeneration) {
          byId('list-events').disabled = false;
          byId('owned-events').setAttribute('aria-busy', 'false');
        }
      }
    }
    byId('list-events').addEventListener('click', () => guarded(() => loadEvents(), true));
    byId('event-status').addEventListener('change', clearEvents);
    byId('next-events').addEventListener('click', () => guarded(() => {
      if (nextEventCursor !== null) return loadEvents(nextEventCursor);
    }, true));
    byId('token').addEventListener('input', clearEvents);
    let scheduleActionsGeneration = 0;
    let nextScheduleActionCursor = null;
    let selectedScheduleAction = null;
    let scheduleActionReconciliationInFlight = false;
    function clearScheduleActionDetail() {
      selectedScheduleAction = null;
      byId('schedule-action-detail').textContent = '';
      byId('schedule-action-detail-state').textContent =
        'Select an action to inspect its exact event and target slot.';
      byId('schedule-action-reconciliation-panel').hidden = true;
      byId('schedule-action-reconciliation-panel').setAttribute('aria-busy', 'false');
      byId('schedule-action-reconcile-confirm').checked = false;
      byId('schedule-action-reconcile-confirm').disabled = true;
      byId('confirm-reschedule-completed').disabled = true;
      byId('schedule-action-reconciliation-state').textContent =
        'Select an action awaiting reconciliation to inspect its exact event and target.';
    }
    function clearScheduleActions() {
      scheduleActionsGeneration += 1;
      nextScheduleActionCursor = null;
      clearScheduleActionDetail();
      byId('list-schedule-actions').disabled = false;
      byId('owned-schedule-actions').replaceChildren();
      byId('owned-schedule-actions').setAttribute('aria-busy', 'false');
      byId('schedule-actions-panel').setAttribute('aria-busy', 'false');
      byId('schedule-actions-state').textContent = '';
      byId('next-schedule-actions').disabled = true;
    }
    function candidateScheduleActionSnapshot(item) {
      const exactKeys = (value, keys) => value && typeof value === 'object' &&
        !Array.isArray(value) && Object.keys(value).length === keys.length &&
        keys.every(key => Object.prototype.hasOwnProperty.call(value, key));
      const itemKeys = [
        'action_kind', 'operation_status', 'source_state_version',
        'action_fingerprint', 'event', 'target',
      ];
      if (!exactKeys(item, itemKeys) ||
          typeof item.action_fingerprint !== 'string' ||
          !/^[0-9a-f]{64}$/.test(item.action_fingerprint) ||
          !['accept', 'decline', 'reschedule'].includes(item.action_kind) ||
          !['in_progress', 'reconciliation_required'].includes(item.operation_status) ||
          !Number.isSafeInteger(item.source_state_version) || item.source_state_version < 1 ||
          !exactKeys(item.event, eventFields)) {
        throw new Error('Invalid candidate schedule action.');
      }
      const event = eventSnapshot(item.event);
      if (item.source_state_version !== event.state_version ||
          !exactKeys(item.target, ['start_at', 'end_at', 'timezone_name']) ||
          !timezoneName(item.target.timezone_name)) {
        throw new Error('Schedule action does not match its source event.');
      }
      const parseInstant = value => {
        if (typeof value !== 'string' || value.length > 40) throw new Error('Invalid target timestamp.');
        const match = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2}(?:\.\d{6})?)([+-]\d{2}:\d{2}(?::\d{2})?)$/.exec(value);
        if (!match || !calendarDate(match[1]) || !localTime(match[2]) || !utcOffset(match[3])) {
          throw new Error('Invalid target timestamp.');
        }
        return localEpoch(match[1], match[2], match[3]);
      };
      const targetStart = parseInstant(item.target.start_at);
      const targetEnd = item.target.end_at === null ? null : parseInstant(item.target.end_at);
      if (targetEnd !== null && targetEnd <= targetStart) throw new Error('Invalid target interval.');
      if (item.action_kind !== 'reschedule' &&
          (item.target.start_at !== event.start_at ||
           item.target.end_at !== event.end_at ||
           item.target.timezone_name !== event.timezone_name)) {
        throw new Error('Non-reschedule action changed its target slot.');
      }
      return {
        action_kind: item.action_kind,
        operation_status: item.operation_status,
        source_state_version: item.source_state_version,
        action_fingerprint: item.action_fingerprint,
        event,
        target: {
          start_at: item.target.start_at,
          end_at: item.target.end_at,
          timezone_name: item.target.timezone_name,
        },
      };
    }
    function renderScheduleActionReconciliation(item) {
      const panel = byId('schedule-action-reconciliation-panel');
      const confirmation = byId('schedule-action-reconcile-confirm');
      const button = byId('confirm-reschedule-completed');
      const supported = ['accept', 'decline', 'reschedule'].includes(item.action_kind);
      const label = item.action_kind === 'accept' ? 'Accept' :
        item.action_kind === 'decline' ? 'Decline' : 'Reschedule';
      confirmation.checked = false;
      confirmation.disabled = true;
      button.disabled = true;
      button.textContent = 'Confirm ' + label.toLowerCase() + ' completed';
      if (supported && item.operation_status === 'reconciliation_required') {
        panel.hidden = false;
        confirmation.disabled = scheduleActionReconciliationInFlight;
        byId('schedule-action-reconciliation-state').textContent =
          'Review the exact event and target above. The server will accept completion only ' +
          'when the sandbox provider independently proves this ' + label.toLowerCase() + ' action.';
      } else {
        panel.hidden = true;
        byId('schedule-action-reconciliation-state').textContent =
          item.operation_status === 'in_progress'
            ? 'A provider call is still live. Wait and refresh; do not reconcile or retry it.'
            : 'Only ambiguous accept, decline, or reschedule actions can be reconciled here.';
      }
    }
    async function reconcileScheduleAction() {
      const item = selectedScheduleAction;
      if (scheduleActionReconciliationInFlight) {
        throw new Error('Wait for the current schedule reconciliation to finish.');
      }
      if (!item || !['accept', 'decline', 'reschedule'].includes(item.action_kind) ||
          item.operation_status !== 'reconciliation_required' ||
          !byId('schedule-action-reconcile-confirm').checked) {
        throw new Error('Select the exact pending calendar action and explicitly confirm its outcome.');
      }
      const generation = scheduleActionsGeneration;
      scheduleActionReconciliationInFlight = true;
      const panel = byId('schedule-action-reconciliation-panel');
      const confirmation = byId('schedule-action-reconcile-confirm');
      const button = byId('confirm-reschedule-completed');
      const label = item.action_kind === 'accept' ? 'Accept' :
        item.action_kind === 'decline' ? 'Decline' : 'Reschedule';
      const expectedStatus = {
        accept: 'accepted',
        decline: 'declined',
        reschedule: 'reschedule_requested',
      }[item.action_kind];
      const expectedTarget = item.action_kind === 'reschedule'
        ? item.target
        : {
            start_at: item.event.start_at,
            end_at: item.event.end_at,
            timezone_name: item.event.timezone_name,
          };
      panel.setAttribute('aria-busy', 'true');
      confirmation.disabled = true;
      button.disabled = true;
      byId('schedule-action-reconciliation-state').textContent =
        'Checking the exact ' + label.toLowerCase() +
        ' action against durable sandbox provider evidence…';
      try {
        const result = await call(
          '/v1/candidate/schedule-actions/reconcile',
          {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
              schema_version: 1,
              event_id: item.event.event_id,
              action_kind: item.action_kind,
              source_state_version: item.source_state_version,
              action_fingerprint: item.action_fingerprint,
              confirm_completed: true,
            }),
          },
          'Reconciliation outcome is uncertain. Reload the recovery inbox before deciding again.',
          true,
        );
        if (generation !== scheduleActionsGeneration) return;
        const exactKeys = (value, keys) => value && typeof value === 'object' &&
          !Array.isArray(value) && Object.keys(value).length === keys.length &&
          keys.every(key => Object.prototype.hasOwnProperty.call(value, key));
        if (!exactKeys(result, ['schema_version', 'action_kind', 'operation_status', 'event']) ||
            result.schema_version !== 1 || result.action_kind !== item.action_kind ||
            result.operation_status !== 'succeeded') {
          throw new Error('Invalid candidate calendar-action reconciliation response.');
        }
        const event = eventSnapshot(result.event);
        if (event.event_id !== item.event.event_id ||
            event.state_version !== item.source_state_version + 1 ||
            event.status !== expectedStatus ||
            event.start_at !== expectedTarget.start_at ||
            event.end_at !== expectedTarget.end_at ||
            event.timezone_name !== expectedTarget.timezone_name) {
          throw new Error('Reconciled event does not match the exact approved calendar action.');
        }
        byId('schedule-action-detail').textContent = JSON.stringify({
          action_kind: item.action_kind,
          operation_status: 'succeeded',
          source_state_version: item.source_state_version,
          event,
          target: expectedTarget,
          recovery_boundary: 'provider_evidence_confirmed_no_retry',
        }, null, 2);
        byId('schedule-action-detail-state').textContent =
          'The sandbox provider proved the exact ' + label.toLowerCase() +
          ' action. No provider action was replayed.';
        panel.hidden = true;
        await loadScheduleActions();
        byId('schedule-actions-state').textContent =
          label + ' reconciled from exact sandbox provider evidence. No calendar action was retried.';
      } catch (error) {
        if (generation === scheduleActionsGeneration) {
          confirmation.checked = false;
          confirmation.disabled = false;
          button.disabled = true;
          byId('schedule-action-reconciliation-state').textContent =
            error.code === 'reconciliation_evidence_unavailable'
              ? 'Provider evidence did not prove this exact calendar action. No state was changed; refresh after evidence is available.'
              : error.code === 'schedule_action_conflict'
                ? 'The action or source version changed. Reload the recovery inbox before deciding again.'
                : 'The outcome could not be confirmed. Reload the recovery inbox before any further action.';
          if (error.code === 'schedule_action_conflict') {
            clearScheduleActions();
            byId('schedule-actions-state').textContent =
              'The selected action changed. Reload pending calendar actions.';
          }
        }
        throw error;
      } finally {
        scheduleActionReconciliationInFlight = false;
        panel.setAttribute('aria-busy', 'false');
        if (generation === scheduleActionsGeneration) {
          confirmation.disabled = !selectedScheduleAction ||
            !['accept', 'decline', 'reschedule'].includes(selectedScheduleAction.action_kind) ||
            selectedScheduleAction.operation_status !== 'reconciliation_required';
          button.disabled = true;
        }
      }
    }
    async function loadScheduleActions(after = null) {
      clearScheduleActions();
      const generation = scheduleActionsGeneration;
      byId('list-schedule-actions').disabled = true;
      byId('schedule-actions-panel').setAttribute('aria-busy', 'true');
      byId('owned-schedule-actions').setAttribute('aria-busy', 'true');
      byId('schedule-actions-state').textContent = 'Loading pending calendar actions…';
      try {
        const page = await call('/v1/candidate/schedule-actions?limit=25' +
          (after === null ? '' : '&after=' + encodeURIComponent(after)), {},
          'Pending calendar action request failed.', true);
        if (generation !== scheduleActionsGeneration) return;
        if (!page || page.schema_version !== 1 || !Array.isArray(page.items) ||
            page.items.length > 25 ||
            !(page.next_after === null || eventId(page.next_after))) {
          throw new Error('Invalid pending calendar action page.');
        }
        const items = page.items.map(candidateScheduleActionSnapshot);
        if (!items.every((item, index) =>
          item.event.event_id > (index ? items[index - 1].event.event_id : (after || '')))) {
          throw new Error('Pending calendar actions are not in canonical order.');
        }
        if (page.next_after !== null &&
            (items.length === 0 || page.next_after !== items[items.length - 1].event.event_id)) {
          throw new Error('Invalid pending calendar action cursor.');
        }
        for (const [index, item] of items.entries()) {
          const row = document.createElement('li');
          row.textContent = item.action_kind + ' — ' + item.operation_status + ' — ' +
            item.event.employer_name + ' — ' + item.event.event_type + ' — ' +
            item.event.local_date + ' ' + item.event.local_start_time + ' ' +
            item.event.utc_offset + ' (' + item.event.timezone_name + ')';
          const button = document.createElement('button');
          button.type = 'button';
          button.textContent = 'Inspect recovery state';
          button.setAttribute('aria-label',
            'Inspect pending calendar action ' + (index + 1) + ': ' + item.event.event_id);
          button.addEventListener('click', () => {
            if (generation !== scheduleActionsGeneration) return;
            selectedScheduleAction = item;
            byId('schedule-action-detail').textContent = JSON.stringify({
              action_kind: item.action_kind,
              operation_status: item.operation_status,
              source_state_version: item.source_state_version,
              action_fingerprint: item.action_fingerprint,
              event: item.event,
              target: item.target,
              recovery_boundary: 'provider_evidence_reconciliation_only',
            }, null, 2);
            byId('schedule-action-detail-state').textContent =
              'Validated owner-scoped recovery snapshot. No provider action was executed.';
            renderScheduleActionReconciliation(item);
          });
          row.append(button);
          byId('owned-schedule-actions').append(row);
        }
        nextScheduleActionCursor = page.next_after;
        byId('next-schedule-actions').disabled = nextScheduleActionCursor === null;
        byId('schedule-actions-state').textContent = pageSummary(
          items.length, 'active action', 'active actions', nextScheduleActionCursor !== null,
          'Read-only recovery discovery; no provider action is executed.');
      } catch (error) {
        if (generation === scheduleActionsGeneration) {
          clearScheduleActions();
          nextScheduleActionCursor = after;
          byId('next-schedule-actions').disabled = after === null;
          byId('schedule-actions-state').textContent = 'Load or retry the pending action page.';
        }
        throw error;
      } finally {
        if (generation === scheduleActionsGeneration) {
          byId('list-schedule-actions').disabled = false;
          byId('owned-schedule-actions').setAttribute('aria-busy', 'false');
          byId('schedule-actions-panel').setAttribute('aria-busy', 'false');
        }
      }
    }
    byId('list-schedule-actions').addEventListener('click', () =>
      guarded(() => loadScheduleActions(), true));
    byId('next-schedule-actions').addEventListener('click', () => guarded(() => {
      if (nextScheduleActionCursor !== null) return loadScheduleActions(nextScheduleActionCursor);
    }, true));
    byId('token').addEventListener('input', clearScheduleActions);
    byId('schedule-action-reconcile-confirm').addEventListener('change', () => {
      const item = selectedScheduleAction;
      byId('confirm-reschedule-completed').disabled =
        scheduleActionReconciliationInFlight || !item ||
        !['accept', 'decline', 'reschedule'].includes(item.action_kind) ||
        item.operation_status !== 'reconciliation_required' ||
        !byId('schedule-action-reconcile-confirm').checked;
    });
    byId('confirm-reschedule-completed').addEventListener('click', () =>
      guarded(() => reconcileScheduleAction(), true));
    const clearOverview = () => { byId('run-overview').textContent = 'Refresh status to load a snapshot.'; };
    const show = (value, preserveOverview = false) => {
      if (!preserveOverview) clearOverview();
      byId('result').textContent = JSON.stringify(value, null, 2);
    };
    const runPath = (suffix) => '/v1/candidate/runs/' + encodeURIComponent(byId('run-id').value) + suffix;
    let applicationsGeneration = 0;
    let nextApplicationCursor = null;
    let applicationDetailGeneration = 0;
    let applicationDetailTrigger = null;
    let selectedApplicationId = null;
    let selectedApplicationVersion = null;
    let applicationVersionFloorId = null;
    let applicationVersionFloor = null;
    let applicationHistoryGeneration = 0;
    function clearApplicationHistory() {
      applicationHistoryGeneration += 1;
      byId('application-history').setAttribute('aria-busy', 'false');
      byId('application-history').textContent = '';
      byId('application-history-state').textContent = '';
    }
    function clearApplicationDetail() {
      if (applicationDetailTrigger && applicationDetailTrigger.isConnected) applicationDetailTrigger.disabled = false;
      applicationDetailTrigger = null;
      clearApplicationHistory();
      selectedApplicationId = null;
      selectedApplicationVersion = null;
      byId('load-application-history').disabled = true;
      applicationDetailGeneration += 1;
      byId('application-detail').setAttribute('aria-busy', 'false');
      byId('application-detail').textContent = '';
      byId('application-detail-state').textContent = '';
    }
    async function loadApplicationDetail(applicationId, minimumVersion, trigger) {
      const versionFloor = applicationVersionFloorId === applicationId &&
        applicationVersionFloor !== null
        ? Math.max(minimumVersion, applicationVersionFloor) : minimumVersion;
      clearApplicationDetail();
      const generation = applicationDetailGeneration;
      applicationDetailTrigger = trigger;
      trigger.disabled = true;
      byId('application-detail').setAttribute('aria-busy', 'true');
      byId('application-detail-state').textContent = 'Loading application…';
      try {
        const detail = await call('/v1/candidate/application?application_id=' + encodeURIComponent(applicationId), {},
          'Application detail request failed.', true);
        if (generation !== applicationDetailGeneration) return;
        const item = detail && detail.application;
        if (detail.schema_version !== 1 || !item || item.application_id !== applicationId ||
            typeof item.job_id !== 'string' || !item.job_id || Array.from(item.job_id).length > 200 ||
            typeof item.job_title !== 'string' || Array.from(item.job_title).length > 500 ||
            typeof item.company_id !== 'string' || Array.from(item.company_id).length > 200 ||
            !['saved', 'applied', 'interview', 'offer', 'rejected', 'withdrawn'].includes(item.status) ||
            !Number.isSafeInteger(item.state_version) || item.state_version < 1 ||
            item.state_version < versionFloor ||
            !['created_at', 'updated_at'].every(key => typeof item[key] === 'string' &&
              item[key].length <= 64 && Number.isFinite(Date.parse(item[key])))) {
          throw new Error('Invalid application detail.');
        }
        const snapshot = {};
        for (const key of ['application_id', 'job_id', 'job_title', 'company_id', 'status', 'state_version', 'created_at', 'updated_at']) snapshot[key] = item[key];
        byId('application-detail').textContent = JSON.stringify(snapshot, null, 2);
        byId('application-detail-state').textContent = 'Read-only application detail.';
        selectedApplicationId = applicationId;
        selectedApplicationVersion = item.state_version;
        applicationVersionFloorId = applicationId;
        applicationVersionFloor = item.state_version;
        byId('load-application-history').disabled = false;
      } catch (error) {
        if (generation === applicationDetailGeneration) {
          clearApplicationDetail();
          byId('application-detail-state').textContent = 'Select the application again to retry.';
        }
        throw error;
      } finally {
        if (generation === applicationDetailGeneration) {
          if (applicationDetailTrigger && applicationDetailTrigger.isConnected) applicationDetailTrigger.disabled = false;
          applicationDetailTrigger = null;
          byId('application-detail').setAttribute('aria-busy', 'false');
        }
      }
    }
    async function loadApplicationHistory() {
      const applicationId = selectedApplicationId;
      if (applicationId === null) return;
      clearApplicationHistory();
      const generation = applicationHistoryGeneration;
      byId('load-application-history').disabled = true;
      byId('application-history').setAttribute('aria-busy', 'true');
      byId('application-history-state').textContent = 'Loading history…';
      try {
        const history = await call('/v1/candidate/application/history?application_id=' + encodeURIComponent(applicationId), {},
          'Application history request failed.', true);
        if (generation !== applicationHistoryGeneration) return;
        const statuses = ['saved', 'applied', 'interview', 'offer', 'rejected', 'withdrawn'];
        const transitions = {saved: ['applied', 'withdrawn'], applied: ['interview', 'rejected', 'withdrawn'],
          interview: ['offer', 'rejected', 'withdrawn'], offer: ['withdrawn'], rejected: [], withdrawn: []};
        if (!history || history.schema_version !== 1 || history.application_id !== applicationId ||
            !Number.isSafeInteger(history.state_version) || history.state_version < 1 ||
            selectedApplicationVersion === null || history.state_version < selectedApplicationVersion ||
            !Array.isArray(history.items) || history.items.length > 4 ||
            history.items.length !== history.state_version - 1 || !history.items.every((item, index) =>
              item && item.sequence === index && statuses.includes(item.from_status) && statuses.includes(item.to_status) &&
              transitions[item.from_status].includes(item.to_status) &&
              typeof item.occurred_at === 'string' && item.occurred_at.length <= 64 && Number.isFinite(Date.parse(item.occurred_at)) &&
              (index === 0 || (item.from_status === history.items[index - 1].to_status &&
                Date.parse(item.occurred_at) >= Date.parse(history.items[index - 1].occurred_at))))) {
          throw new Error('Invalid application history.');
        }
        selectedApplicationVersion = history.state_version;
        applicationVersionFloorId = applicationId;
        applicationVersionFloor = history.state_version;
        const snapshot = {schema_version: 1, application_id: applicationId, state_version: history.state_version,
          items: history.items.map(item => ({sequence: item.sequence, from_status: item.from_status,
            to_status: item.to_status, occurred_at: item.occurred_at}))};
        byId('application-history').textContent = JSON.stringify(snapshot, null, 2);
        byId('application-history-state').textContent = history.items.length ? 'Read-only application history.' : 'No status transitions yet.';
      } catch (error) {
        if (generation === applicationHistoryGeneration) {
          clearApplicationHistory();
          byId('load-application-history').disabled = false;
          byId('application-history-state').textContent = 'Load history again to retry.';
        }
        throw error;
      } finally {
        if (generation === applicationHistoryGeneration) {
          byId('load-application-history').disabled = false;
          byId('application-history').setAttribute('aria-busy', 'false');
        }
      }
    }
    byId('load-application-history').addEventListener(
      'click', () => guarded(loadApplicationHistory, true));
    function clearApplications() {
      clearApplicationDetail();
      applicationVersionFloorId = null;
      applicationVersionFloor = null;
      applicationsGeneration += 1;
      nextApplicationCursor = null;
      byId('list-applications').disabled = false;
      byId('owned-applications').setAttribute('aria-busy', 'false');
      byId('owned-applications').replaceChildren();
      byId('applications-state').textContent = '';
      byId('next-applications').disabled = true;
    }
    async function loadApplications(after = null) {
      clearApplications();
      const generation = applicationsGeneration;
      const selectedStatus = byId('application-status').value;
      byId('list-applications').disabled = true;
      byId('owned-applications').setAttribute('aria-busy', 'true');
      byId('applications-state').textContent = 'Loading…';
      try {
        const page = await call('/v1/candidate/applications?limit=25' +
          (selectedStatus === '' ? '' : '&status=' + encodeURIComponent(selectedStatus)) +
          (after === null ? '' : '&after=' + encodeURIComponent(after)), {},
          'Applications request failed.', true);
        if (generation !== applicationsGeneration) return;
        // Canonical whitespace is validated by the server (Python strip differs
        // from JavaScript trim, notably for U+FEFF). Treat returned IDs as opaque.
        const identifier = value => typeof value === 'string' &&
          Array.from(value).length >= 1 && Array.from(value).length <= 200;
        const statuses = ['saved', 'applied', 'interview', 'offer', 'rejected', 'withdrawn'];
        if (!page || page.schema_version !== 1 || !Array.isArray(page.items) || page.items.length > 25 ||
            !(page.next_after === null || identifier(page.next_after)) || !page.items.every(item =>
              item && identifier(item.application_id) && identifier(item.job_id) &&
              typeof item.job_title === 'string' && Array.from(item.job_title).length <= 500 &&
              typeof item.company_id === 'string' && Array.from(item.company_id).length <= 200 &&
              statuses.includes(item.status) &&
              (selectedStatus === '' || item.status === selectedStatus) &&
              Number.isSafeInteger(item.state_version) && item.state_version >= 1)) {
          throw new Error('Invalid application page.');
        }
        const applicationIds = page.items.map(item => item.application_id);
        // SQLite compares UTF-8 text by Unicode scalar value. JavaScript's
        // relational operators compare UTF-16 code units, which reverses some
        // BMP/supplementary pairs (for example U+E000 and U+1F600).
        const compareIdentifiers = (left, right) => {
          const leftScalars = Array.from(left, character => character.codePointAt(0));
          const rightScalars = Array.from(right, character => character.codePointAt(0));
          for (let index = 0; index < Math.min(leftScalars.length, rightScalars.length); index += 1) {
            if (leftScalars[index] !== rightScalars[index]) return leftScalars[index] - rightScalars[index];
          }
          return leftScalars.length - rightScalars.length;
        };
        const cursorFloor = after === null || applicationIds.length === 0 ? null :
          compareIdentifiers(applicationIds[0], after);
        if (new Set(applicationIds).size !== applicationIds.length ||
            applicationIds.some((identifier, index) =>
              index > 0 && compareIdentifiers(identifier, applicationIds[index - 1]) <= 0) ||
            (cursorFloor !== null && (cursorFloor < 0 ||
              (page.next_after !== null && cursorFloor === 0))) ||
            (after !== null && page.next_after !== null && compareIdentifiers(page.next_after, after) <= 0) ||
            (page.next_after !== null && page.next_after !== page.items.at(-1).application_id)) {
          throw new Error('Invalid application cursor.');
        }
        for (const [index, item] of page.items.entries()) {
          const row = document.createElement('li');
          row.textContent = (item.job_title || item.job_id) + ' — ' + item.company_id +
            ' — ' + item.status + ' — version ' + item.state_version + ' — ' + item.application_id;
          const button = document.createElement('button');
          button.type = 'button';
          button.textContent = 'View application';
          // The ordinal remains unique even when an accessibility tree folds
          // distinct whitespace sequences inside otherwise-valid opaque IDs.
          button.setAttribute('aria-label', 'View application ' + (index + 1) + ': ' + item.application_id);
          button.addEventListener('click', () => {
            if (generation === applicationsGeneration) guarded(() =>
              loadApplicationDetail(item.application_id, item.state_version, button), true);
          });
          row.append(button);
          byId('owned-applications').append(row);
        }
        nextApplicationCursor = page.next_after;
        byId('next-applications').disabled = nextApplicationCursor === null;
        byId('applications-state').textContent = pageSummary(
          page.items.length, 'application', 'applications', nextApplicationCursor !== null,
          'Read-only snapshots.');
      } catch (error) {
        if (generation === applicationsGeneration) {
          clearApplications();
          nextApplicationCursor = after;
          byId('next-applications').disabled = after === null;
          byId('applications-state').textContent = 'Load or retry the application page.';
        }
        throw error;
      } finally {
        if (generation === applicationsGeneration) {
          byId('list-applications').disabled = false;
          byId('owned-applications').setAttribute('aria-busy', 'false');
        }
      }
    }
    byId('list-applications').addEventListener(
      'click', () => guarded(() => loadApplications(), true));
    byId('next-applications').addEventListener('click', () => guarded(() => {
      if (nextApplicationCursor !== null) return loadApplications(nextApplicationCursor);
    }, true));
    byId('application-status').addEventListener('change', clearApplications);
    byId('token').addEventListener('input', clearApplications);
    function clearRunList() {
      listGeneration += 1;
      nextRunCursor = null;
      byId('list-runs').disabled = false;
      byId('owned-runs').setAttribute('aria-busy', 'false');
      byId('owned-runs').replaceChildren();
      byId('list-state').textContent = '';
      byId('next-runs').disabled = true;
    }
    const runPhases = ['search', 'decision', 'resume', 'application_prepare', 'application_approval',
      'application_submit', 'application_reconciliation', 'message_prepare', 'message_approval',
      'message_send', 'message_reconciliation', 'track', 'interview_coordination',
      'interview_approval', 'interview_accept', 'interview_reconciliation', 'complete', 'failed'];
    const validRunFlags = item =>
      item.terminal === ['complete', 'failed'].includes(item.phase) &&
      (!item.terminal || !item.waiting_for_human);
    const approvalDetailFields = {
      approve_application: ['job_id', 'job_title', 'company', 'company_id',
        'candidate_snapshot_sha256', 'application_id', 'application_version',
        'application_status', 'artifact_content', 'artifact_sha256'],
      approve_message: ['message_id', 'sender', 'recipient', 'subject', 'body'],
      approve_interview: ['event_id', 'employer', 'event_type', 'location', 'local_date',
        'local_start_time', 'local_end_date', 'local_end_time', 'timezone', 'utc_offset',
        'end_utc_offset', 'status'],
    };
    const approvalPhases = {
      approve_application: 'application_approval',
      approve_message: 'message_approval',
      approve_interview: 'interview_approval',
    };
    const hasExactFields = (value, fields) => value && typeof value === 'object' &&
      !Array.isArray(value) && Object.keys(value).length === fields.length &&
      fields.every(field => Object.hasOwn(value, field));
    const approvalTextLimits = {
      approve_application: {job_id: 200, job_title: 500, company: 200, company_id: 200,
        application_id: 200, application_status: 20, artifact_content: 100000},
      approve_message: {message_id: 200, sender: 200, recipient: 200, subject: 500, body: 100000},
      approve_interview: {event_id: 200, employer: 500, event_type: 50, location: 2000,
        local_date: 50, local_start_time: 50, local_end_date: 50, local_end_time: 50,
        timezone: 100, utc_offset: 20, end_utc_offset: 20, status: 50},
    };
    const validApprovalText = (value, maximum) => {
      if (typeof value !== 'string' || Array.from(value).length > maximum ||
          /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f]/.test(value)) return false;
      try { encodeURIComponent(value); } catch (error) { return false; }
      return true;
    };
    const communicationIdentifier = value => typeof value === 'string' &&
      /^[A-Za-z0-9][A-Za-z0-9._:@+-]{0,199}$/.test(value);
    const normalizedMessageText = (value, maximum, header = false) =>
      validApprovalText(value, maximum) && value.length > 0 &&
      !/^\p{White_Space}|\p{White_Space}$/u.test(value) &&
      (!header || !/[\u0000-\u001f\u007f-\u009f]/.test(value)) &&
      (header || !value.includes('\r'));
    const normalizedApplicationText = (value, maximum) =>
      validApprovalText(value, maximum) && value.length > 0 &&
      !/^\p{White_Space}|\p{White_Space}$/u.test(value) && !value.includes('\r');
    const sha256Hex = async value => Array.from(new Uint8Array(
      await crypto.subtle.digest('SHA-256', new TextEncoder().encode(value))))
      .map(byte => byte.toString(16).padStart(2, '0')).join('');
    const canonicalJson = value => {
      if (Array.isArray(value)) return '[' + value.map(canonicalJson).join(',') + ']';
      if (value && typeof value === 'object') return '{' + Object.keys(value).sort()
        .map(key => JSON.stringify(key) + ':' + canonicalJson(value[key])).join(',') + '}';
      return JSON.stringify(value);
    };
    const approvalFingerprint = (kind, title, details) => sha256Hex(canonicalJson({
      details, kind, title,
    }));
    const validApprovalDetails = async (kind, value) => {
      const fields = approvalDetailFields[kind];
      if (!fields || !hasExactFields(value, fields)) return false;
      if (kind === 'approve_application') {
        return normalizedApplicationText(value.job_id, 200) &&
          normalizedApplicationText(value.job_title, 500) &&
          normalizedApplicationText(value.company, 200) &&
          (value.company_id === null || normalizedApplicationText(value.company_id, 200)) &&
          typeof value.candidate_snapshot_sha256 === 'string' &&
          /^[0-9a-f]{64}$/.test(value.candidate_snapshot_sha256) &&
          normalizedApplicationText(value.application_id, 200) &&
          value.application_status === 'saved' &&
          Number.isSafeInteger(value.application_version) && value.application_version >= 1 &&
          normalizedApplicationText(value.artifact_content, 100000) &&
          typeof value.artifact_sha256 === 'string' && /^[0-9a-f]{64}$/.test(value.artifact_sha256) &&
          await sha256Hex(value.artifact_content) === value.artifact_sha256;
      }
      if (kind === 'approve_message') {
        return communicationIdentifier(value.message_id) &&
          communicationIdentifier(value.sender) && communicationIdentifier(value.recipient) &&
          normalizedMessageText(value.subject, approvalTextLimits[kind].subject, true) &&
          normalizedMessageText(value.body, approvalTextLimits[kind].body);
      }
      if (kind === 'approve_interview') {
        const nullableFields = ['local_end_date', 'local_end_time', 'end_utc_offset'];
        const validScalars = fields.every(field => validApprovalText(value[field], approvalTextLimits[kind][field]) ||
          (nullableFields.includes(field) && value[field] === null));
        const endValues = nullableFields.map(field => value[field]);
        if (!validScalars || !eventId(value.event_id) ||
            !['interview', 'trial_day', 'phone_call', 'video_call', 'other'].includes(value.event_type) ||
            !['proposed', 'reschedule_requested'].includes(value.status) ||
            !calendarDate(value.local_date) || !localTime(value.local_start_time) ||
            !timezoneName(value.timezone) || !utcOffset(value.utc_offset) ||
            !(endValues.every(item => item === null) ||
              (calendarDate(value.local_end_date) && localTime(value.local_end_time) &&
                utcOffset(value.end_utc_offset)))) return false;
        const start = localEpoch(value.local_date, value.local_start_time, value.utc_offset);
        if (!timezoneMatches(value.timezone, start, value.local_date, value.local_start_time)) return false;
        if (endValues.every(item => item === null)) return true;
        const end = localEpoch(value.local_end_date, value.local_end_time, value.end_utc_offset);
        return end > start && timezoneMatches(value.timezone, end, value.local_end_date, value.local_end_time);
      }
      return fields.every(field => validApprovalText(value[field], approvalTextLimits[kind][field]));
    };
    async function loadRunList(after = null) {
      clearRunList();
      const generation = listGeneration;
      const selectedPhase = byId('run-phase').value;
      byId('list-runs').disabled = true;
      byId('owned-runs').setAttribute('aria-busy', 'true');
      byId('list-state').textContent = 'Loading…';
      try {
        const page = await call('/v1/candidate/run-statuses?limit=25' +
          (selectedPhase === '' ? '' : '&phase=' + encodeURIComponent(selectedPhase)) +
          (after === null ? '' : '&after=' + encodeURIComponent(after)), {},
          'Run statuses request failed.', true);
        if (generation !== listGeneration) return;
        const validId = value => typeof value === 'string' && /^[A-Za-z0-9][A-Za-z0-9._:@+-]{0,199}$/.test(value);
        if (page.schema_version !== 1 || !Array.isArray(page.items) || page.items.length > 25 ||
            !(page.next_after === null || validId(page.next_after)) ||
            !page.items.every(item => item && validId(item.run_id) && runPhases.includes(item.phase) &&
              Number.isSafeInteger(item.state_version) && item.state_version >= 0 &&
              typeof item.waiting_for_human === 'boolean' && typeof item.terminal === 'boolean' &&
              (selectedPhase === '' || item.phase === selectedPhase))) {
          throw new Error('Invalid run page.');
        }
        if (!page.items.every((item, index) => item.run_id >
              (index ? page.items[index - 1].run_id : (after || ''))) ||
            (page.next_after !== null && page.next_after !== page.items.at(-1).run_id)) {
          throw new Error('Invalid run cursor.');
        }
        for (const item of page.items) {
          const row = document.createElement('li');
          const button = document.createElement('button');
          button.type = 'button';
          button.textContent = item.run_id + ' — ' + item.phase.replaceAll('_', ' ');
          button.addEventListener('click', () => {
            if (generation !== listGeneration) return;
            latestStartRequest += 1;
            selectRun(item.run_id, item.state_version);
            byId('result').textContent = 'Run selected. Refresh status or load its current prompt.';
          });
          row.append(button); byId('owned-runs').append(row);
        }
        nextRunCursor = page.next_after;
        byId('next-runs').disabled = nextRunCursor === null;
        byId('list-state').textContent = pageSummary(
          page.items.length, 'run', 'runs', nextRunCursor !== null,
          page.items.length ? 'Select a run to inspect.' : '');
      } catch (error) {
        if (generation === listGeneration) {
          clearRunList();
          nextRunCursor = after;
          byId('next-runs').disabled = after === null;
          byId('list-state').textContent = after === null ? 'Load my runs to retry.' : 'Next page failed. Retry Next page.';
        }
        throw error;
      } finally {
        if (generation === listGeneration) {
          byId('list-runs').disabled = false;
          byId('owned-runs').setAttribute('aria-busy', 'false');
        }
      }
    }
    byId('list-runs').addEventListener('click', () => guarded(() => loadRunList(), true));
    byId('next-runs').addEventListener('click', () => guarded(() => {
      if (nextRunCursor !== null) return loadRunList(nextRunCursor);
    }, true));
    byId('run-phase').addEventListener('change', clearRunList);
    byId('token').addEventListener('input', clearRunList);
    function invalidateApprovalPrompt(message = 'Load the current approval prompt.') {
      approvalPromptGeneration += 1;
      approvalPrompt = null;
      byId('action-title').textContent = message;
      byId('action-details').textContent = '';
      byId('approve').disabled = true;
      byId('decline').disabled = true;
      activePromptLoadGeneration = null;
      byId('prompt').disabled = startInFlight || statusInFlight || decisionInFlight || recoveryInFlight || promptInFlight;
    }
    function setReconciliationAttestation(id, enabled) {
      const checkbox = byId(id); checkbox.checked = false; checkbox.disabled = !enabled; }
    function invalidateApplicationReconciliation(message =
      'Refresh a run in application reconciliation before recording independently verified provider evidence.') {
      reconciliationAvailable = false;
      reconciliationVersion = null;
      byId('reconciliation-state').textContent = message;
      byId('provider-submission-id').value = '';
      byId('provider-submission-id').disabled = true;
      setReconciliationAttestation('application-reconciliation-verified', false);
      byId('confirm-submitted').disabled = true; byId('confirm-not-submitted').disabled = true;
    }
    function enableApplicationReconciliation(version) {
      if (reconciliationVersion !== version) byId('provider-submission-id').value = '';
      reconciliationAvailable = true;
      reconciliationVersion = version;
      byId('reconciliation-state').textContent =
        'Verify the provider outcome outside this sandbox, then record exactly one result for the displayed version.';
      byId('provider-submission-id').disabled = false;
      setReconciliationAttestation('application-reconciliation-verified', true);
      byId('confirm-submitted').disabled = true;
      byId('confirm-not-submitted').disabled = true;
    }
    function invalidateMessageReconciliation(message =
      'Refresh a run in message reconciliation before recording the independently verified delivery outcome.') {
      messageReconciliationAvailable = false;
      messageReconciliationVersion = null;
      byId('message-reconciliation-state').textContent = message;
      setReconciliationAttestation('message-reconciliation-verified', false);
      byId('confirm-delivered').disabled = true; byId('confirm-not-delivered').disabled = true;
    }
    function enableMessageReconciliation(version) {
      messageReconciliationAvailable = true;
      messageReconciliationVersion = version;
      byId('message-reconciliation-state').textContent =
        'Verify the provider outcome outside this sandbox, then record exactly one result for the displayed version.';
      setReconciliationAttestation('message-reconciliation-verified', true);
      byId('confirm-delivered').disabled = true;
      byId('confirm-not-delivered').disabled = true;
    }
    function invalidateInterviewReconciliation(message =
      'Refresh a run in interview reconciliation before recording independently verified calendar evidence.') {
      interviewReconciliationAvailable = false;
      interviewReconciliationVersion = null;
      byId('interview-reconciliation-state').textContent = message;
      byId('provider-event-id').value = '';
      byId('provider-event-id').disabled = true;
      setReconciliationAttestation('interview-reconciliation-verified', false);
      byId('confirm-calendar-completed').disabled = true; byId('confirm-calendar-not-completed').disabled = true;
    }
    function enableInterviewReconciliation(version) {
      if (interviewReconciliationVersion !== version) byId('provider-event-id').value = '';
      interviewReconciliationAvailable = true;
      interviewReconciliationVersion = version;
      byId('interview-reconciliation-state').textContent =
        'Verify the calendar provider outcome outside this sandbox, then record one result for the displayed version.';
      byId('provider-event-id').disabled = false;
      setReconciliationAttestation('interview-reconciliation-verified', true);
      byId('confirm-calendar-completed').disabled = true;
      byId('confirm-calendar-not-completed').disabled = true;
    }
    function bindReconciliationAttestation(id, available, buttons) {
      byId(id).addEventListener('change', event => { const enabled = available() && event.currentTarget.checked;
        for (const button of buttons) byId(button).disabled = !enabled; });
    }
    bindReconciliationAttestation('application-reconciliation-verified', () => reconciliationAvailable, ['confirm-submitted', 'confirm-not-submitted']);
    bindReconciliationAttestation('message-reconciliation-verified', () => messageReconciliationAvailable, ['confirm-delivered', 'confirm-not-delivered']);
    bindReconciliationAttestation('interview-reconciliation-verified', () => interviewReconciliationAvailable, ['confirm-calendar-completed', 'confirm-calendar-not-completed']);
    function invalidateReconciliationForVersion(version) {
      if (reconciliationAvailable && reconciliationVersion !== version) {
        invalidateApplicationReconciliation(
          'Run version changed. Refresh the application reconciliation state.');
      }
      if (messageReconciliationAvailable && messageReconciliationVersion !== version) {
        invalidateMessageReconciliation(
          'Run version changed. Refresh the message reconciliation state.');
      }
      if (interviewReconciliationAvailable && interviewReconciliationVersion !== version) {
        invalidateInterviewReconciliation(
          'Run version changed. Refresh the interview reconciliation state.');
      }
    }
    function invalidateAllReconciliation(message) {
      invalidateApplicationReconciliation(message);
      invalidateMessageReconciliation(message);
      invalidateInterviewReconciliation(message);
    }
    function selectRun(runId, minimumVersion = null) {
      clearOverview();
      selectedRunVersion = minimumVersion;
      inputContextGeneration += 1;
      latestResultRequest += 1;
      byId('run-id').value = runId;
      invalidateApprovalPrompt();
      invalidateApplicationReconciliation();
      invalidateMessageReconciliation();
      invalidateInterviewReconciliation();
    }
    async function call(path, options = {}, safeError = null, preserveOverview = false) {
      if (!preserveOverview) clearOverview();
      const renderRaw = safeError === null;
      const resultRequest = ++latestResultRequest;
      const token = byId('token').value;
      const contextGeneration = inputContextGeneration;
      if (!token) throw new Error('Bearer token is required.');
      try {
        const response = await fetch(path, {
          ...options,
          headers: {Authorization: 'Bearer ' + token, ...(options.headers || {})},
        });
        const payload = await response.json();
        if (contextGeneration !== inputContextGeneration) {
          throw new Error('Inputs changed; reload the current state.');
        }
        if (renderRaw && resultRequest === latestResultRequest) show({status: response.status, payload});
        if (!response.ok) {
          const error = new Error(renderRaw ? (payload.message || payload.error || 'Request failed.') : safeError);
          error.status = response.status;
          error.code = payload.error;
          throw error;
        }
        return payload;
      } catch (error) {
        if (!renderRaw) {
          const safe = new Error(safeError);
          safe.status = error.status;
          safe.code = error.code;
          error = safe;
        }
        error.resultRequest = resultRequest;
        throw error;
      }
    }
    async function guarded(operation, preserveOverview = false) {
      try { await operation(); } catch (error) {
        if (error.resultRequest === undefined || error.resultRequest === latestResultRequest) {
          show({error: String(error.message || error)}, preserveOverview);
        }
      }
    }
    byId('start').addEventListener('click', () => guarded(async () => {
      if (startInFlight) throw new Error('A run start is already in progress.');
      if (statusInFlight || promptInFlight || recoveryInFlight || decisionInFlight || reconciliationInFlight) {
        throw new Error('Wait for the current workflow request to finish.');
      }
      startInFlight = true;
      byId('start').disabled = true;
      byId('start-panel').setAttribute('aria-busy', 'true');
      const requestNumber = ++latestStartRequest;
      const startContextGeneration = inputContextGeneration;
      const requestedRunId = byId('start-run-id').value;
      try {
        const payload = await call('/v1/candidate/runs', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({schema_version: 1, run_id: requestedRunId,
            keyword: byId('keyword').value, candidate_profile: byId('profile').value,
            location: byId('location').value}),
        }, 'Run start request failed.');
        if (!payload || typeof payload !== 'object' || Array.isArray(payload) ||
            Object.keys(payload).length !== 2 || !Object.hasOwn(payload, 'run_id') ||
            !Object.hasOwn(payload, 'phase') ||
            typeof payload.run_id !== 'string' || !/^scoped-v2:[0-9a-f]{128}$/.test(payload.run_id) ||
            !runPhases.includes(payload.phase)) {
          throw new Error('Invalid run start response.');
        }
        if (requestNumber === latestStartRequest &&
            startContextGeneration === inputContextGeneration) {
          show({status: 201, payload: {run_id: payload.run_id, phase: payload.phase}});
          selectRun(payload.run_id);
        }
      } finally {
        startInFlight = false;
        byId('start').disabled = false;
        byId('start-panel').setAttribute('aria-busy', 'false');
        byId('prompt').disabled = statusInFlight || decisionInFlight || recoveryInFlight || promptInFlight;
      }
    }));
    function invalidateInputContext() {
      clearOverview();
      selectedRunVersion = null;
      inputContextGeneration += 1;
      latestResultRequest += 1;
      latestStartRequest += 1;
      invalidateApprovalPrompt();
      invalidateApplicationReconciliation();
      invalidateMessageReconciliation();
      invalidateInterviewReconciliation();
      byId('result').textContent = 'Inputs changed. Reload the current state.';
    }
    byId('run-id').addEventListener('input', invalidateInputContext);
    byId('token').addEventListener('input', invalidateInputContext);
    for (const id of ['start-run-id', 'keyword', 'location', 'profile']) {
      byId(id).addEventListener('input', invalidateInputContext);
    }
    byId('clear-session').addEventListener('click', () => {
      for (const id of ['token', 'profile', 'keyword', 'location', 'run-id', 'start-run-id', 'run-phase', 'application-status', 'event-status']) byId(id).value = '';
      clearEvents(); clearApplications(); clearRunList(); clearCommunications(); invalidateInputContext();
      byId('result').textContent = 'Session cleared from this tab. Enter credentials again to continue.';
    });
    byId('status').addEventListener('click', () => guarded(async () => {
      if (statusInFlight) throw new Error('A status refresh is already in progress.');
      if (startInFlight) throw new Error('Wait for the run start to finish.');
      if (promptInFlight || recoveryInFlight || decisionInFlight || reconciliationInFlight) throw new Error('Wait for the workflow action to finish.');
      statusInFlight = true;
      byId('status').disabled = true;
      byId('inspect-panel').setAttribute('aria-busy', 'true');
      clearOverview();
      const runId = byId('run-id').value;
      const statusContextGeneration = inputContextGeneration;
      try {
        const snapshot = await call(runPath('/status'), {}, 'Status request failed.');
        if (statusContextGeneration !== inputContextGeneration ||
            runId !== byId('run-id').value) return;
        const statusFields = ['schema_version', 'run_id', 'state_version', 'phase',
          'waiting_for_human', 'terminal'];
        if (!snapshot || typeof snapshot !== 'object' || Array.isArray(snapshot) ||
            Object.keys(snapshot).length !== statusFields.length ||
            !statusFields.every(field => Object.hasOwn(snapshot, field)) ||
            snapshot.schema_version !== 1 || snapshot.run_id !== runId ||
            !Number.isSafeInteger(snapshot.state_version) || snapshot.state_version < 0 ||
            (selectedRunVersion !== null && snapshot.state_version < selectedRunVersion) ||
            !runPhases.includes(snapshot.phase) || typeof snapshot.waiting_for_human !== 'boolean' ||
            typeof snapshot.terminal !== 'boolean' || !validRunFlags(snapshot)) {
          throw new Error('Invalid status snapshot.');
        }
        selectedRunVersion = snapshot.state_version;
        if (snapshot.phase === 'application_reconciliation' && snapshot.waiting_for_human) {
          enableApplicationReconciliation(snapshot.state_version);
        } else {
          invalidateApplicationReconciliation();
        }
        if (snapshot.phase === 'message_reconciliation' && snapshot.waiting_for_human) {
          enableMessageReconciliation(snapshot.state_version);
        } else {
          invalidateMessageReconciliation();
        }
        if (snapshot.phase === 'interview_reconciliation' && snapshot.waiting_for_human) {
          enableInterviewReconciliation(snapshot.state_version);
        } else {
          invalidateInterviewReconciliation();
        }
        if (approvalPrompt && (snapshot.state_version !== approvalPrompt.state_version ||
            approvalPhases[approvalPrompt.action_kind] !== snapshot.phase ||
            !snapshot.waiting_for_human)) {
          invalidateApprovalPrompt('Run state changed. Load the current approval prompt.');
        }
        show({status: 200, payload: Object.fromEntries(
          statusFields.map(field => [field, snapshot[field]])
        )});
        const state = snapshot.terminal ? 'Finished' : snapshot.waiting_for_human ? 'Your decision is needed' : 'In progress';
        byId('run-overview').textContent = state + ' — ' + snapshot.phase.replaceAll('_', ' ') +
          ' (version ' + snapshot.state_version + '). Run: ' + snapshot.run_id;
      } catch (error) {
        if (statusContextGeneration === inputContextGeneration &&
            runId === byId('run-id').value) {
          invalidateApprovalPrompt('Status could not be verified. Load the current approval prompt.');
          invalidateApplicationReconciliation('Status could not be verified. Refresh run status.');
          invalidateMessageReconciliation('Status could not be verified. Refresh run status.');
          invalidateInterviewReconciliation('Status could not be verified. Refresh run status.');
        }
        throw error;
      } finally {
        statusInFlight = false;
        byId('status').disabled = false;
        byId('inspect-panel').setAttribute('aria-busy', 'false');
        byId('prompt').disabled = startInFlight || decisionInFlight || recoveryInFlight || promptInFlight;
      }
    }));
    byId('continue').addEventListener('click', () => guarded(async () => {
      if (startInFlight) throw new Error('Wait for the run start to finish.');
      if (decisionInFlight) throw new Error('Wait for the current decision to finish.');
      if (promptInFlight) throw new Error('Wait for the approval prompt to finish loading.');
      if (statusInFlight) throw new Error('Wait for the status refresh to finish.');
      if (recoveryInFlight) throw new Error('Recovery is already running.');
      if (reconciliationInFlight) throw new Error('Wait for reconciliation to finish.');
      recoveryInFlight = true;
      byId('continue').disabled = true;
      byId('prompt').disabled = true;
      byId('approve').disabled = true;
      byId('decline').disabled = true;
      invalidateAllReconciliation(
        'Recovery may change workflow state. Refresh run status before reconciliation.');
      try {
        const runId = byId('run-id').value;
        const requestNumber = latestResultRequest + 1;
        const payload = await call(runPath('/continue'), {method: 'POST'}, 'Recovery request failed.');
        if (requestNumber !== latestResultRequest) return;
        if (!payload || typeof payload !== 'object' || Array.isArray(payload) ||
            Object.keys(payload).length !== 2 || payload.run_id !== runId ||
            !Object.hasOwn(payload, 'phase') || !runPhases.includes(payload.phase)) {
          throw new Error('Invalid recovery response.');
        }
        if (requestNumber === latestResultRequest) {
          show({status: 200, payload: {run_id: payload.run_id, phase: payload.phase}});
        }
        invalidateApprovalPrompt('Recovery finished. Load the current approval prompt.');
      } catch (error) {
        if (error.code === 'recovery_unavailable') {
          byId('approve').disabled = !approvalPrompt;
          byId('decline').disabled = !approvalPrompt;
          error.message = 'Recovery is unavailable while a decision is pending. Use the current approval prompt.';
        } else if (error.code === 'approval_conflict') {
          invalidateApprovalPrompt('Run state changed during recovery. Refresh run status.');
        } else {
          invalidateApprovalPrompt('Recovery result is uncertain. Load the current approval prompt.');
        }
        throw error;
      } finally {
        recoveryInFlight = false;
        byId('continue').disabled = false;
        byId('prompt').disabled = false;
      }
    }));
    byId('prompt').addEventListener('click', () => guarded(async () => {
      if (startInFlight) throw new Error('Wait for the run start to finish.');
      if (decisionInFlight) throw new Error('Wait for the current decision to finish.');
      if (recoveryInFlight) throw new Error('Wait for recovery to finish.');
      if (statusInFlight) throw new Error('Wait for the status refresh to finish.');
      if (promptInFlight) throw new Error('An approval prompt is already loading.');
      if (reconciliationInFlight) throw new Error('Wait for reconciliation to finish.');
      promptInFlight = true;
      invalidateApprovalPrompt('Loading approval prompt…');
      const promptGeneration = approvalPromptGeneration;
      const promptRunId = byId('run-id').value;
      activePromptLoadGeneration = promptGeneration;
      byId('prompt').disabled = true;
      byId('approve').disabled = true;
      byId('decline').disabled = true;
      try {
        const loadedPrompt = await call('/v1/candidate/runs/' + encodeURIComponent(promptRunId) + '/approval', {},
          'Approval prompt request failed.');
        if (promptGeneration !== approvalPromptGeneration || promptRunId !== byId('run-id').value) return;
        const approvalDetailsValid = loadedPrompt && typeof loadedPrompt === 'object' &&
          !Array.isArray(loadedPrompt) && Object.hasOwn(loadedPrompt, 'action_kind') &&
          Object.hasOwn(loadedPrompt, 'details') &&
          await validApprovalDetails(loadedPrompt.action_kind, loadedPrompt.details);
        const fingerprintValid = approvalDetailsValid &&
          typeof loadedPrompt.title === 'string' &&
          typeof loadedPrompt.action_fingerprint === 'string' &&
          await approvalFingerprint(loadedPrompt.action_kind, loadedPrompt.title, loadedPrompt.details) ===
            loadedPrompt.action_fingerprint;
        if (promptGeneration !== approvalPromptGeneration || promptRunId !== byId('run-id').value) return;
        const fields = ['schema_version', 'run_id', 'state_version', 'action_kind', 'title',
          'details', 'action_fingerprint', 'allowed_decisions'];
        if (!loadedPrompt || typeof loadedPrompt !== 'object' || Array.isArray(loadedPrompt) ||
            Object.keys(loadedPrompt).length !== fields.length || !fields.every(key => Object.hasOwn(loadedPrompt, key)) ||
            loadedPrompt.schema_version !== 1 || loadedPrompt.run_id !== promptRunId ||
            !Number.isSafeInteger(loadedPrompt.state_version) || loadedPrompt.state_version < 0 ||
            (selectedRunVersion !== null && loadedPrompt.state_version < selectedRunVersion) ||
            !Object.hasOwn(approvalDetailFields, loadedPrompt.action_kind) ||
            !validApprovalText(loadedPrompt.title, 500) || !loadedPrompt.title.trim() ||
            !approvalDetailsValid || !fingerprintValid ||
            typeof loadedPrompt.action_fingerprint !== 'string' || !/^[0-9a-f]{64}$/.test(loadedPrompt.action_fingerprint) ||
            !Array.isArray(loadedPrompt.allowed_decisions) || loadedPrompt.allowed_decisions.length !== 2 ||
            !['approve', 'decline'].every(value => loadedPrompt.allowed_decisions.includes(value))) {
          throw new Error('Invalid approval prompt. Load it again.');
        }
        selectedRunVersion = loadedPrompt.state_version;
        invalidateReconciliationForVersion(selectedRunVersion);
        approvalPrompt = loadedPrompt;
        byId('action-title').textContent = loadedPrompt.title;
        byId('action-details').textContent = JSON.stringify(loadedPrompt.details, null, 2);
        byId('approve').disabled = false;
        byId('decline').disabled = false;
      } catch (error) {
        if (promptGeneration === approvalPromptGeneration) {
          byId('action-title').textContent = error.code === 'approval_unavailable'
            ? 'Approval is no longer available. Refresh run status.'
            : error.code === 'approval_conflict'
              ? 'Run state changed while loading approval. Refresh run status.'
              : 'Approval prompt unavailable. Load it again.';
        }
        throw error;
      } finally {
        promptInFlight = false;
        if (activePromptLoadGeneration === promptGeneration) {
          activePromptLoadGeneration = null;
        }
        byId('prompt').disabled = startInFlight || statusInFlight || decisionInFlight || recoveryInFlight;
      }
    }));
    async function decide(decision) {
      if (startInFlight) throw new Error('Wait for the run start to finish.');
      if (recoveryInFlight) throw new Error('Wait for recovery to finish.');
      if (promptInFlight) throw new Error('Wait for the approval prompt to finish loading.');
      if (statusInFlight) throw new Error('Wait for the status refresh to finish.');
      if (!approvalPrompt) throw new Error('Load the current prompt first.');
      if (decisionInFlight) throw new Error('A decision is already being submitted.');
      if (reconciliationInFlight) throw new Error('Wait for reconciliation to finish.');
      decisionInFlight = true;
      byId('approve').disabled = true;
      byId('decline').disabled = true;
      byId('prompt').disabled = true;
      byId('continue').disabled = true;
      const payload = {schema_version: 1, run_id: approvalPrompt.run_id,
        state_version: approvalPrompt.state_version,
        action_fingerprint: approvalPrompt.action_fingerprint, decision};
      const requestNumber = latestResultRequest + 1;
      let completionMessage = 'Decision result is uncertain. Load the current approval prompt.';
      invalidateAllReconciliation(
        'Decision may change workflow state. Refresh run status before reconciliation.');
      try {
        const result = await call('/v1/candidate/runs/' + encodeURIComponent(payload.run_id) + '/approval', {method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify(payload)}, 'Decision request failed.');
        if (requestNumber !== latestResultRequest) return;
        if (!result || typeof result !== 'object' || Array.isArray(result) ||
            Object.keys(result).length !== 2 || result.run_id !== payload.run_id ||
            !Object.hasOwn(result, 'phase') || !runPhases.includes(result.phase)) {
          throw new Error('Invalid decision response.');
        }
        if (requestNumber === latestResultRequest) {
          show({status: 200, payload: {run_id: result.run_id, phase: result.phase}});
        }
        completionMessage = 'Decision finished. Load the current prompt.';
      } catch (error) {
        if (error.code === 'approval_conflict') {
          completionMessage = 'Approval changed. Load the current approval prompt.';
        } else if (error.code === 'approval_unavailable') {
          completionMessage = 'Approval is no longer available. Refresh run status.';
        }
        throw error;
      } finally {
        decisionInFlight = false;
        invalidateApprovalPrompt(completionMessage);
        byId('continue').disabled = false;
      }
    }
    byId('approve').addEventListener('click', () => guarded(() => decide('approve')));
    byId('decline').addEventListener('click', () => guarded(() => decide('decline')));
    const validProviderSubmissionId = value => {
      if (typeof value !== 'string' || value.length < 1 || Array.from(value).length > 1000 ||
          value !== value.trim() || /[\u0000-\u001f\u007f]/.test(value)) return false;
      try { encodeURIComponent(value); } catch (error) { return false; }
      return true;
    };
    const reconciliationResultPhases = {
      application: new Set(['message_prepare', 'message_approval', 'message_send',
        'message_reconciliation', 'track', 'interview_coordination', 'interview_approval', 'interview_accept',
        'interview_reconciliation', 'complete', 'failed']),
      message: new Set(['track',
        'interview_coordination', 'interview_approval', 'interview_accept',
        'interview_reconciliation', 'complete', 'failed']),
      interview: new Set(['complete', 'failed']),
    };
    const validReconciliationResult = (result, runId, allowedPhases) =>
      result && typeof result === 'object' && !Array.isArray(result) &&
      Object.keys(result).length === 2 && result.run_id === runId &&
      Object.hasOwn(result, 'phase') && allowedPhases.has(result.phase);
    async function reconcileApplication(submitted) {
      if (!reconciliationAvailable || selectedRunVersion === null ||
          reconciliationVersion !== selectedRunVersion) {
        throw new Error('Refresh the application reconciliation state first.');
      }
      if (startInFlight || statusInFlight || promptInFlight || recoveryInFlight || decisionInFlight) {
        throw new Error('Wait for the current workflow request to finish.');
      }
      if (reconciliationInFlight) throw new Error('Reconciliation is already being submitted.');
      const runId = byId('run-id').value;
      const observedVersion = reconciliationVersion;
      const providerSubmissionId = byId('provider-submission-id').value;
      if (submitted && !validProviderSubmissionId(providerSubmissionId)) {
        throw new Error('A valid provider submission ID is required.');
      }
      reconciliationInFlight = true;
      byId('reconciliation-panel').setAttribute('aria-busy', 'true');
      invalidateApplicationReconciliation('Recording verified provider evidence…');
      try {
        const request = {schema_version: 1, state_version: observedVersion, submitted};
        if (submitted) request.provider_submission_id = providerSubmissionId;
        const result = await call('/v1/candidate/runs/' + encodeURIComponent(runId) +
          '/application-reconciliation', {method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(request)}, 'Application reconciliation request failed.');
        if (!validReconciliationResult(
            result, runId, reconciliationResultPhases.application)) {
          throw new Error('Invalid application reconciliation response.');
        }
        show({status: 200, payload: {run_id: result.run_id, phase: result.phase}});
        byId('provider-submission-id').value = '';
        invalidateApprovalPrompt('Reconciliation finished. Load the current approval prompt.');
        invalidateApplicationReconciliation('Reconciliation finished. Refresh run status.');
      } catch (error) {
        invalidateApplicationReconciliation(error.code === 'approval_conflict'
          ? 'Run state changed. Refresh run status before reconciling.'
          : 'Reconciliation result is uncertain. Refresh run status before retrying.');
        throw error;
      } finally {
        reconciliationInFlight = false;
        byId('reconciliation-panel').setAttribute('aria-busy', 'false');
      }
    }
    byId('confirm-submitted').addEventListener('click', () =>
      guarded(() => reconcileApplication(true)));
    byId('confirm-not-submitted').addEventListener('click', () =>
      guarded(() => reconcileApplication(false)));
    async function reconcileMessage(delivered) {
      if (!messageReconciliationAvailable || selectedRunVersion === null ||
          messageReconciliationVersion !== selectedRunVersion) {
        throw new Error('Refresh the message reconciliation state first.');
      }
      if (startInFlight || statusInFlight || promptInFlight || recoveryInFlight || decisionInFlight) {
        throw new Error('Wait for the current workflow request to finish.');
      }
      if (reconciliationInFlight) throw new Error('Reconciliation is already being submitted.');
      const runId = byId('run-id').value;
      const observedVersion = messageReconciliationVersion;
      reconciliationInFlight = true;
      byId('message-reconciliation-panel').setAttribute('aria-busy', 'true');
      invalidateMessageReconciliation('Recording verified provider outcome…');
      try {
        const result = await call('/v1/candidate/runs/' + encodeURIComponent(runId) +
          '/message-reconciliation', {method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({schema_version: 1, state_version: observedVersion, delivered})},
          'Message reconciliation request failed.');
        if (!validReconciliationResult(
            result, runId, reconciliationResultPhases.message)) {
          throw new Error('Invalid message reconciliation response.');
        }
        show({status: 200, payload: {run_id: result.run_id, phase: result.phase}});
        invalidateApprovalPrompt('Reconciliation finished. Load the current approval prompt.');
        invalidateMessageReconciliation('Reconciliation finished. Refresh run status.');
      } catch (error) {
        invalidateMessageReconciliation(error.code === 'approval_conflict'
          ? 'Run state changed. Refresh run status before reconciling.'
          : 'Reconciliation result is uncertain. Refresh run status before retrying.');
        throw error;
      } finally {
        reconciliationInFlight = false;
        byId('message-reconciliation-panel').setAttribute('aria-busy', 'false');
      }
    }
    byId('confirm-delivered').addEventListener('click', () =>
      guarded(() => reconcileMessage(true)));
    byId('confirm-not-delivered').addEventListener('click', () =>
      guarded(() => reconcileMessage(false)));
    async function reconcileInterview(completed) {
      if (!interviewReconciliationAvailable || selectedRunVersion === null ||
          interviewReconciliationVersion !== selectedRunVersion) {
        throw new Error('Refresh the interview reconciliation state first.');
      }
      if (startInFlight || statusInFlight || promptInFlight || recoveryInFlight || decisionInFlight) {
        throw new Error('Wait for the current workflow request to finish.');
      }
      if (reconciliationInFlight) throw new Error('Reconciliation is already being submitted.');
      const runId = byId('run-id').value;
      const observedVersion = interviewReconciliationVersion;
      const providerEventId = byId('provider-event-id').value;
      if (completed && !validProviderSubmissionId(providerEventId)) {
        throw new Error('A valid provider event ID is required.');
      }
      reconciliationInFlight = true;
      byId('interview-reconciliation-panel').setAttribute('aria-busy', 'true');
      invalidateInterviewReconciliation('Recording verified calendar-provider evidence…');
      try {
        const request = {schema_version: 1, state_version: observedVersion, completed};
        if (completed) request.provider_event_id = providerEventId;
        const result = await call('/v1/candidate/runs/' + encodeURIComponent(runId) +
          '/interview-reconciliation', {method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(request)}, 'Interview reconciliation request failed.');
        if (!validReconciliationResult(
            result, runId, reconciliationResultPhases.interview)) {
          throw new Error('Invalid interview reconciliation response.');
        }
        show({status: 200, payload: {run_id: result.run_id, phase: result.phase}});
        invalidateApprovalPrompt('Reconciliation finished. Load the current approval prompt.');
        invalidateInterviewReconciliation('Reconciliation finished. Refresh run status.');
      } catch (error) {
        invalidateInterviewReconciliation(error.code === 'approval_conflict'
          ? 'Run state changed. Refresh run status before reconciling.'
          : 'Reconciliation result is uncertain. Refresh run status before retrying.');
        throw error;
      } finally {
        reconciliationInFlight = false;
        byId('interview-reconciliation-panel').setAttribute('aria-busy', 'false');
      }
    }
    byId('confirm-calendar-completed').addEventListener('click', () =>
      guarded(() => reconcileInterview(true)));
    byId('confirm-calendar-not-completed').addEventListener('click', () =>
      guarded(() => reconcileInterview(false)));

    const communicationMessageFields = [
      'message_id', 'thread_id', 'sender', 'recipient', 'subject',
      'body', 'direction', 'created_at', 'in_reply_to',
    ];
    const communicationPreviewFields = [
      'schema_version', 'reply_id', 'parent_message_id', 'thread_id',
      'state_version', 'status', 'action_fingerprint', 'parent', 'reply',
    ];
    const communicationExecutionFields = [
      'schema_version', 'reply_id', 'parent_message_id', 'thread_id',
      'state_version', 'action_fingerprint', 'operation_id', 'status', 'reply',
    ];
    let messagesGeneration = 0;
    let nextMessageCursor = null;
    let selectedParentMessage = null;
    let replyPreviewGeneration = 0;
    let replyExecutionGeneration = 0;
    let selectedReplyPreview = null;
    let selectedReplyExecution = null;
    let replyExecutionKnown = false;
    let communicationWriteInFlight = false;
    const communicationText = (value, maximum) =>
      typeof value === 'string' && value.length > 0 && Array.from(value).length <= maximum;
    const exactCommunicationObject = (value, fields) =>
      value !== null && typeof value === 'object' && !Array.isArray(value) &&
      Object.keys(value).length === fields.length && fields.every(field => Object.hasOwn(value, field));
    function validCommunicationMessage(item) {
      return exactCommunicationObject(item, communicationMessageFields) &&
        communicationIdentifier(item.message_id) && communicationIdentifier(item.thread_id) &&
        communicationIdentifier(item.sender) && communicationIdentifier(item.recipient) &&
        communicationText(item.subject, 500) && communicationText(item.body, 100000) &&
        ['inbound', 'outbound', 'draft'].includes(item.direction) &&
        typeof item.created_at === 'string' && item.created_at.length <= 64 &&
        Number.isFinite(Date.parse(item.created_at)) &&
        (item.in_reply_to === null || communicationIdentifier(item.in_reply_to));
    }
    function validCommunicationPreview(preview) {
      return exactCommunicationObject(preview, communicationPreviewFields) &&
        preview.schema_version === 1 && communicationIdentifier(preview.reply_id) &&
        communicationIdentifier(preview.parent_message_id) && communicationIdentifier(preview.thread_id) &&
        Number.isSafeInteger(preview.state_version) && preview.state_version >= 1 &&
        ['draft', 'approved'].includes(preview.status) &&
        typeof preview.action_fingerprint === 'string' && /^[0-9a-f]{64}$/.test(preview.action_fingerprint) &&
        validCommunicationMessage(preview.parent) && validCommunicationMessage(preview.reply) &&
        preview.parent.message_id === preview.parent_message_id &&
        preview.reply.message_id === preview.reply_id &&
        preview.parent.direction === 'inbound' &&
        (preview.reply.direction === 'draft' ||
          (preview.reply.direction === 'outbound' && preview.status === 'approved')) &&
        preview.parent.thread_id === preview.thread_id &&
        preview.reply.thread_id === preview.parent.thread_id &&
        preview.reply.in_reply_to === preview.parent.message_id &&
        preview.reply.sender === preview.parent.recipient &&
        preview.reply.recipient === preview.parent.sender;
    }
    function validReplyExecution(execution) {
      return exactCommunicationObject(execution, communicationExecutionFields) &&
        execution.schema_version === 1 &&
        communicationIdentifier(execution.reply_id) &&
        communicationIdentifier(execution.parent_message_id) &&
        communicationIdentifier(execution.thread_id) &&
        Number.isSafeInteger(execution.state_version) && execution.state_version >= 1 &&
        typeof execution.action_fingerprint === 'string' &&
        /^[0-9a-f]{64}$/.test(execution.action_fingerprint) &&
        communicationIdentifier(execution.operation_id) &&
        ['prepared', 'in_progress', 'reconciliation_required', 'delivered', 'failed'].includes(execution.status) &&
        validCommunicationMessage(execution.reply) &&
        execution.reply.message_id === execution.reply_id &&
        execution.reply.thread_id === execution.thread_id &&
        execution.reply.in_reply_to === execution.parent_message_id &&
        (execution.status === 'delivered'
          ? execution.reply.direction === 'outbound'
          : execution.reply.direction === 'draft');
    }
    function compareCommunicationIds(left, right) {
      const leftScalars = Array.from(left, character => character.codePointAt(0));
      const rightScalars = Array.from(right, character => character.codePointAt(0));
      for (let index = 0; index < Math.min(leftScalars.length, rightScalars.length); index += 1) {
        if (leftScalars[index] !== rightScalars[index]) return leftScalars[index] - rightScalars[index];
      }
      return leftScalars.length - rightScalars.length;
    }
    function communicationMessageSnapshot(message) {
      return Object.fromEntries(communicationMessageFields.map(key => [key, message[key]]));
    }
    function setCommunicationWriteBusy(busy) {
      communicationWriteInFlight = busy;
      byId('import-message').disabled = busy;
      byId('create-reply-draft').disabled = busy ||
        !selectedParentMessage || selectedParentMessage.direction !== 'inbound';
      byId('approve-reply-preview').disabled = busy || !selectedReplyPreview ||
        selectedReplyPreview.status !== 'draft' || !byId('reply-approval-confirm').checked;
      const approved = Boolean(selectedReplyPreview && selectedReplyPreview.status === 'approved');
      const execution = selectedReplyExecution;
      const canExecute = approved && replyExecutionKnown &&
        selectedReplyPreview.reply.direction === 'draft' &&
        (!execution || execution.status === 'prepared');
      byId('reply-send-confirm').disabled = busy || !canExecute;
      byId('execute-reply').disabled = busy || !canExecute || !byId('reply-send-confirm').checked;
      byId('refresh-reply-execution').disabled = busy || !approved;
      const canReconcile = approved && replyExecutionKnown && execution &&
        execution.status === 'reconciliation_required';
      byId('reply-reconcile-confirm').disabled = busy || !canReconcile;
      byId('confirm-reply-delivered').disabled = busy || !canReconcile ||
        !byId('reply-reconcile-confirm').checked;
      byId('confirm-reply-not-delivered').disabled = busy || !canReconcile ||
        !byId('reply-reconcile-confirm').checked;
    }
    function clearReplyPreview(message = 'Load a saved preview or create a new draft.') {
      replyPreviewGeneration += 1;
      replyExecutionGeneration += 1;
      selectedReplyPreview = null;
      selectedReplyExecution = null;
      replyExecutionKnown = false;
      byId('reply-parent-preview').textContent = '';
      byId('reply-body-preview').textContent = '';
      byId('reply-preview-state').textContent = message;
      byId('reply-preview-panel').setAttribute('aria-busy', 'false');
      byId('reply-approval-confirm').checked = false;
      byId('reply-approval-confirm').disabled = true;
      byId('approve-reply-preview').disabled = true;
      byId('reply-execution-panel').hidden = true;
      byId('reply-execution-state').textContent =
        'Approve the exact reply before executing it in the no-network sandbox.';
      byId('reply-send-confirm').checked = false;
      byId('reply-reconcile-confirm').checked = false;
      byId('reply-send-confirm').disabled = true;
      byId('reply-reconcile-confirm').disabled = true;
      byId('execute-reply').disabled = true;
      byId('refresh-reply-execution').disabled = true;
      byId('confirm-reply-delivered').disabled = true;
      byId('confirm-reply-not-delivered').disabled = true;
    }
    function clearSelectedCommunicationParent() {
      selectedParentMessage = null;
      byId('selected-parent-state').textContent =
        'Select an owned inbound message before composing a reply.';
      byId('create-reply-draft').disabled = true;
      clearReplyPreview();
    }
    function clearCommunications() {
      messagesGeneration += 1;
      nextMessageCursor = null;
      selectedParentMessage = null;
      byId('list-messages').disabled = false;
      byId('owned-messages').setAttribute('aria-busy', 'false');
      byId('owned-messages').replaceChildren();
      byId('messages-state').textContent = '';
      byId('next-messages').disabled = true;
      byId('communication-import-state').textContent = '';
      byId('selected-parent-state').textContent =
        'Select an owned inbound message before composing a reply.';
      byId('reply-draft-state').textContent = '';
      for (const id of [
        'communication-message-id', 'communication-thread-id', 'communication-sender',
        'communication-subject', 'communication-body', 'reply-id', 'reply-subject',
        'reply-body', 'load-reply-id',
      ]) byId(id).value = '';
      byId('communication-import-panel').setAttribute('aria-busy', 'false');
      byId('communication-inbox-panel').setAttribute('aria-busy', 'false');
      byId('reply-compose-panel').setAttribute('aria-busy', 'false');
      clearReplyPreview();
      setCommunicationWriteBusy(communicationWriteInFlight);
    }
    function renderCommunicationMessage(item) {
      const row = document.createElement('li');
      const button = document.createElement('button');
      button.type = 'button';
      const action = item.direction === 'inbound' ? 'Select inbound parent' :
        item.direction === 'draft' ? 'Open saved reply preview' : 'Outbound message';
      button.textContent = action + ': ' + item.subject + ' — ' + item.sender +
        ' (' + item.direction + ')';
      button.disabled = item.direction === 'outbound';
      if (item.direction === 'inbound') {
        button.addEventListener('click', () => guarded(async () => {
          selectedParentMessage = communicationMessageSnapshot(item);
          byId('selected-parent-state').textContent =
            'Selected inbound message ' + item.message_id + ' from ' + item.sender + '.';
          byId('reply-id').value = '';
          byId('reply-subject').value = item.subject.startsWith('Re: ')
            ? item.subject : 'Re: ' + item.subject;
          byId('reply-body').value = '';
          byId('load-reply-id').value = '';
          clearReplyPreview('Review the selected parent, then create a new reply preview.');
          setCommunicationWriteBusy(communicationWriteInFlight);
        }, true));
      } else if (item.direction === 'draft') {
        button.addEventListener('click', () =>
          guarded(() => loadReplyPreview(item.message_id), true));
      }
      row.append(button);
      byId('owned-messages').append(row);
    }
    async function loadMessages(after = null) {
      if (after === null) {
        messagesGeneration += 1;
        nextMessageCursor = null;
        byId('owned-messages').replaceChildren();
        clearSelectedCommunicationParent();
      }
      const generation = messagesGeneration;
      byId('list-messages').disabled = true;
      byId('next-messages').disabled = true;
      byId('owned-messages').setAttribute('aria-busy', 'true');
      byId('communication-inbox-panel').setAttribute('aria-busy', 'true');
      byId('messages-state').textContent = 'Loading owned messages…';
      try {
        const query = '/v1/candidate/communications/messages?limit=25' +
          (after === null ? '' : '&after=' + encodeURIComponent(after));
        const page = await call(query, {}, 'Messages request failed.', true);
        if (generation !== messagesGeneration) return;
        if (!exactCommunicationObject(page, ['schema_version', 'items', 'next_cursor']) ||
            page.schema_version !== 1 || !Array.isArray(page.items) || page.items.length > 25 ||
            !(page.next_cursor === null || communicationIdentifier(page.next_cursor)) ||
            !page.items.every(validCommunicationMessage)) {
          throw new Error('Invalid candidate message page.');
        }
        const ids = page.items.map(item => item.message_id);
        if (new Set(ids).size !== ids.length ||
            ids.some((id, index) => index > 0 &&
              compareCommunicationIds(id, ids[index - 1]) <= 0) ||
            (after !== null && ids.length > 0 && compareCommunicationIds(ids[0], after) <= 0) ||
            (page.next_cursor !== null &&
              (!ids.length || page.next_cursor !== ids[ids.length - 1] ||
                (after !== null && compareCommunicationIds(page.next_cursor, after) <= 0)))) {
          throw new Error('Invalid candidate message cursor.');
        }
        for (const item of page.items) renderCommunicationMessage(item);
        nextMessageCursor = page.next_cursor;
        byId('next-messages').disabled = nextMessageCursor === null;
        byId('messages-state').textContent = pageSummary(
          page.items.length, 'message', 'messages', nextMessageCursor !== null,
        );
      } catch (error) {
        if (generation === messagesGeneration) {
          byId('owned-messages').replaceChildren();
          nextMessageCursor = null;
          byId('next-messages').disabled = true;
          byId('messages-state').textContent =
            'Messages could not be loaded. Reload the page to retry.';
        }
        throw error;
      } finally {
        if (generation === messagesGeneration) {
          byId('list-messages').disabled = false;
          byId('owned-messages').setAttribute('aria-busy', 'false');
          byId('communication-inbox-panel').setAttribute('aria-busy', 'false');
        }
      }
    }
    function renderReplyPreview(preview) {
      replyExecutionGeneration += 1;
      selectedReplyExecution = null;
      replyExecutionKnown = preview.status !== 'approved';
      selectedReplyPreview = preview;
      selectedParentMessage = communicationMessageSnapshot(preview.parent);
      byId('load-reply-id').value = preview.reply_id;
      byId('reply-id').value = preview.reply_id;
      byId('selected-parent-state').textContent =
        'Selected inbound message ' + preview.parent_message_id + '.';
      byId('reply-parent-preview').textContent =
        JSON.stringify(communicationMessageSnapshot(preview.parent), null, 2);
      byId('reply-body-preview').textContent =
        JSON.stringify(communicationMessageSnapshot(preview.reply), null, 2);
      byId('reply-preview-state').textContent = preview.reply.direction === 'outbound'
        ? 'Reply delivered in the sandbox. Operation status is shown below.'
        : preview.status === 'approved'
          ? 'Approved. Approval only; no message has been sent. Version ' + preview.state_version + '.'
          : 'Draft preview ready. Review the exact parent and reply before approval. Version ' +
            preview.state_version + '.';
      byId('reply-approval-confirm').checked = false;
      byId('reply-approval-confirm').disabled = preview.status !== 'draft';
      byId('approve-reply-preview').disabled = true;
      byId('reply-execution-panel').hidden = preview.status !== 'approved';
      byId('reply-execution-state').textContent = preview.status === 'approved'
        ? 'Checking the durable sandbox execution state…'
        : 'Approve the exact reply before executing it in the no-network sandbox.';
      byId('reply-send-confirm').checked = false;
      byId('reply-reconcile-confirm').checked = false;
      setCommunicationWriteBusy(communicationWriteInFlight);
    }
    async function loadReplyPreview(replyId = byId('load-reply-id').value) {
      if (!communicationIdentifier(replyId)) throw new Error('Enter a valid saved reply ID.');
      const generation = ++replyPreviewGeneration;
      byId('reply-preview-panel').setAttribute('aria-busy', 'true');
      byId('reply-preview-state').textContent = 'Loading the saved reply preview…';
      byId('approve-reply-preview').disabled = true;
      try {
        const preview = await call(
          '/v1/candidate/communications/reply-drafts?reply_id=' + encodeURIComponent(replyId),
          {}, 'Reply preview request failed.', true,
        );
        if (generation !== replyPreviewGeneration) return;
        if (!validCommunicationPreview(preview) || preview.reply_id !== replyId) {
          throw new Error('Invalid saved reply preview.');
        }
        renderReplyPreview(preview);
        if (preview.status === 'approved') {
          try { await refreshReplyExecution(preview, generation); }
          catch (_) { /* Keep the exact preview visible; status remains fail-closed. */ }
        }
      } catch (error) {
        if (generation === replyPreviewGeneration) {
          clearReplyPreview('Saved preview unavailable or stale. Verify the reply ID and reload.');
          byId('load-reply-id').value = replyId;
        }
        throw error;
      } finally {
        if (generation === replyPreviewGeneration) {
          byId('reply-preview-panel').setAttribute('aria-busy', 'false');
        }
      }
    }
    async function importSyntheticMessage() {
      if (communicationWriteInFlight) throw new Error('Wait for the current communication write to finish.');
      const messageId = byId('communication-message-id').value;
      const body = {
        schema_version: 1,
        message_id: messageId,
        thread_id: byId('communication-thread-id').value,
        sender: byId('communication-sender').value,
        subject: byId('communication-subject').value,
        body: byId('communication-body').value,
      };
      if (!communicationIdentifier(messageId)) throw new Error('Enter a valid synthetic message ID.');
      communicationWriteInFlight = true;
      setCommunicationWriteBusy(true);
      byId('communication-import-panel').setAttribute('aria-busy', 'true');
      byId('communication-import-state').textContent = 'Importing synthetic message…';
      try {
        const result = await call(
          '/v1/candidate/communications/import',
          {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)},
          'Synthetic message import failed.', true,
        );
        if (!exactCommunicationObject(result, ['schema_version', 'message']) ||
            result.schema_version !== 1 || !validCommunicationMessage(result.message) ||
            result.message.message_id !== messageId || result.message.direction !== 'inbound') {
          throw new Error('Invalid synthetic message import response.');
        }
        byId('communication-import-state').textContent =
          'Synthetic inbound message imported. Recipient was assigned from your authenticated identity.';
        await loadMessages();
      } finally {
        communicationWriteInFlight = false;
        setCommunicationWriteBusy(false);
        byId('communication-import-panel').setAttribute('aria-busy', 'false');
      }
    }
    async function createReplyDraft() {
      if (communicationWriteInFlight) throw new Error('Wait for the current communication write to finish.');
      if (!selectedParentMessage || selectedParentMessage.direction !== 'inbound') {
        throw new Error('Select an owned inbound parent before creating a reply.');
      }
      const replyId = byId('reply-id').value;
      if (!communicationIdentifier(replyId)) throw new Error('Enter a valid new reply ID.');
      const parentId = selectedParentMessage.message_id;
      const body = {
        schema_version: 1,
        reply_id: replyId,
        parent_message_id: parentId,
        subject: byId('reply-subject').value,
        body: byId('reply-body').value,
      };
      clearReplyPreview('Creating a sandbox reply draft…');
      const activeGeneration = replyPreviewGeneration;
      communicationWriteInFlight = true;
      setCommunicationWriteBusy(true);
      byId('reply-compose-panel').setAttribute('aria-busy', 'true');
      byId('reply-draft-state').textContent = 'Saving the reply draft and exact preview…';
      try {
        const preview = await call(
          '/v1/candidate/communications/reply-drafts',
          {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)},
          'Reply draft creation failed.', true,
        );
        if (activeGeneration !== replyPreviewGeneration) return;
        if (!validCommunicationPreview(preview) || preview.reply_id !== replyId ||
            preview.parent_message_id !== parentId || preview.status !== 'draft') {
          throw new Error('Invalid reply draft preview response.');
        }
        renderReplyPreview(preview);
        byId('reply-draft-state').textContent =
          'Draft saved in the local sandbox. Inspect both snapshots before approval.';
      } catch (error) {
        if (activeGeneration === replyPreviewGeneration) {
          clearReplyPreview('Draft result is unavailable. Reload the saved reply ID before retrying.');
          byId('load-reply-id').value = replyId;
        }
        throw error;
      } finally {
        communicationWriteInFlight = false;
        setCommunicationWriteBusy(false);
        byId('reply-compose-panel').setAttribute('aria-busy', 'false');
      }
    }
    async function approveReplyPreview() {
      if (communicationWriteInFlight) throw new Error('Wait for the current communication write to finish.');
      const preview = selectedReplyPreview;
      if (!preview || preview.status !== 'draft' || !byId('reply-approval-confirm').checked) {
        throw new Error('Review the exact draft and explicitly confirm before approval.');
      }
      const generation = replyPreviewGeneration;
      communicationWriteInFlight = true;
      setCommunicationWriteBusy(true);
      byId('reply-preview-panel').setAttribute('aria-busy', 'true');
      byId('reply-preview-state').textContent = 'Recording the exact version-bound approval…';
      try {
        const approved = await call(
          '/v1/candidate/communications/reply-drafts/approve',
          {method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
              schema_version: 1, reply_id: preview.reply_id,
              state_version: preview.state_version,
              action_fingerprint: preview.action_fingerprint,
            })},
          'Reply approval result is uncertain. Reload the saved preview.', true,
        );
        if (generation !== replyPreviewGeneration) return;
        if (!validCommunicationPreview(approved) || approved.reply_id !== preview.reply_id ||
            approved.parent_message_id !== preview.parent_message_id ||
            approved.action_fingerprint !== preview.action_fingerprint ||
            approved.status !== 'approved' || approved.state_version !== preview.state_version + 1) {
          throw new Error('Invalid reply approval receipt.');
        }
        renderReplyPreview(approved);
        byId('reply-preview-state').textContent =
          'Approved. Approval only; no message has been sent. Version ' + approved.state_version + '.';
        try { await refreshReplyExecution(approved, generation); }
        catch (_) { /* Keep the approved preview visible; execution status remains unavailable. */ }
      } catch (error) {
        if (generation === replyPreviewGeneration) {
          const replyId = preview.reply_id;
          clearReplyPreview(error.code === 'reply_preview_conflict'
            ? 'Preview changed. Reload the saved preview before deciding again.'
            : 'Approval outcome is uncertain. Reload the saved preview before deciding again.');
          byId('load-reply-id').value = replyId;
        }
        throw error;
      } finally {
        communicationWriteInFlight = false;
        setCommunicationWriteBusy(false);
        byId('reply-preview-panel').setAttribute('aria-busy', 'false');
      }
    }
    async function refreshReplyExecution(preview, generation = replyPreviewGeneration) {
      if (!preview || preview.status !== 'approved') return;
      const executionGeneration = ++replyExecutionGeneration;
      selectedReplyExecution = null;
      replyExecutionKnown = false;
      byId('reply-execution-panel').hidden = false;
      byId('reply-execution-state').textContent = 'Checking the durable sandbox execution state…';
      setCommunicationWriteBusy(communicationWriteInFlight);
      const query = 'reply_id=' + encodeURIComponent(preview.reply_id) +
        '&action_fingerprint=' + encodeURIComponent(preview.action_fingerprint);
      try {
        const execution = await call(
          '/v1/candidate/communications/reply-drafts/execution?' + query,
          {}, 'Sandbox execution status is unavailable. Refresh before retrying.', true,
        );
        if (generation !== replyPreviewGeneration ||
            executionGeneration !== replyExecutionGeneration) return;
        if (!validReplyExecution(execution) ||
            execution.reply_id !== preview.reply_id ||
            execution.parent_message_id !== preview.parent_message_id ||
            execution.thread_id !== preview.thread_id ||
            execution.state_version !== preview.state_version ||
            execution.action_fingerprint !== preview.action_fingerprint) {
          throw new Error('Invalid sandbox reply execution snapshot.');
        }
        renderReplyExecution(execution);
      } catch (error) {
        if (generation === replyPreviewGeneration &&
            executionGeneration === replyExecutionGeneration) {
          if (error.status === 404 && error.code === 'not_found') {
            selectedReplyExecution = null;
            replyExecutionKnown = true;
            byId('reply-execution-state').textContent =
              'No sandbox execution is recorded. A second explicit confirmation is required to execute this approved reply.';
            setCommunicationWriteBusy(communicationWriteInFlight);
            return;
          }
          replyExecutionKnown = false;
          byId('reply-execution-state').textContent =
            'Execution status could not be verified. Do not retry until you refresh this status.';
          setCommunicationWriteBusy(communicationWriteInFlight);
        }
        throw error;
      }
    }
    function renderReplyExecution(execution) {
      selectedReplyExecution = execution;
      replyExecutionKnown = true;
      byId('reply-send-confirm').checked = false;
      byId('reply-reconcile-confirm').checked = false;
      const messages = {
        prepared: 'The approved reply is prepared but has not started. You may explicitly execute it.',
        in_progress: 'A sandbox provider call is still live. Do not retry; refresh the status.',
        reconciliation_required: 'The provider outcome is ambiguous. Check the provider evidence before choosing an outcome.',
        delivered: 'Delivered in the no-network sandbox. Further send attempts are disabled.',
        failed: 'The operation failed. Reload the exact preview and verify its current approval state.',
      };
      byId('reply-execution-state').textContent =
        messages[execution.status] + ' Operation: ' + execution.operation_id + '.';
      setCommunicationWriteBusy(communicationWriteInFlight);
    }
    async function executeReplyPreview() {
      if (communicationWriteInFlight) throw new Error('Wait for the current communication write to finish.');
      const preview = selectedReplyPreview;
      if (!preview || preview.status !== 'approved' ||
          preview.reply.direction !== 'draft' || !replyExecutionKnown ||
          (selectedReplyExecution && selectedReplyExecution.status !== 'prepared') ||
          !byId('reply-send-confirm').checked) {
        throw new Error('Review the exact approved reply and explicitly confirm sandbox execution.');
      }
      const generation = replyPreviewGeneration;
      communicationWriteInFlight = true;
      setCommunicationWriteBusy(true);
      byId('reply-preview-panel').setAttribute('aria-busy', 'true');
      byId('reply-execution-state').textContent = 'Executing the explicitly approved reply in the no-network sandbox…';
      try {
        const execution = await call(
          '/v1/candidate/communications/reply-drafts/execute',
          {method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
              schema_version: 1, reply_id: preview.reply_id,
              state_version: preview.state_version,
              action_fingerprint: preview.action_fingerprint,
              confirm_send: true,
            })},
          'Reply execution outcome is uncertain. Refresh the durable execution status before retrying.',
          true,
        );
        if (generation !== replyPreviewGeneration) return;
        if (!validReplyExecution(execution) ||
            execution.reply_id !== preview.reply_id ||
            execution.parent_message_id !== preview.parent_message_id ||
            execution.thread_id !== preview.thread_id ||
            execution.state_version !== preview.state_version ||
            execution.action_fingerprint !== preview.action_fingerprint) {
          throw new Error('Invalid sandbox reply execution response.');
        }
        if (execution.status === 'delivered') {
          renderReplyPreview({...preview, reply: execution.reply});
        }
        renderReplyExecution(execution);
        if (execution.status === 'delivered') {
          byId('reply-preview-state').textContent =
            'Reply delivered in the no-network sandbox. No real message was sent.';
        }
      } catch (error) {
        if (generation === replyPreviewGeneration) {
          if (error.code === 'reply_reapproval_required') {
            await loadReplyPreview(preview.reply_id);
            byId('reply-preview-state').textContent =
              'The provider confirmed no delivery. Review the exact reply and record a fresh approval before retrying.';
            return;
          }
          clearReplyPreview(
            'Reply execution outcome is uncertain. Reload the saved preview and check the durable execution status before deciding again.'
          );
          byId('load-reply-id').value = preview.reply_id;
        }
        throw error;
      } finally {
        communicationWriteInFlight = false;
        setCommunicationWriteBusy(false);
        byId('reply-preview-panel').setAttribute('aria-busy', 'false');
      }
    }
    async function reconcileReplyExecution(delivered) {
      if (communicationWriteInFlight) throw new Error('Wait for the current communication write to finish.');
      const preview = selectedReplyPreview;
      if (!preview || preview.status !== 'approved' || !selectedReplyExecution ||
          selectedReplyExecution.status !== 'reconciliation_required' ||
          !byId('reply-reconcile-confirm').checked || typeof delivered !== 'boolean') {
        throw new Error('Refresh the ambiguous execution and explicitly confirm the provider outcome.');
      }
      const generation = replyPreviewGeneration;
      communicationWriteInFlight = true;
      setCommunicationWriteBusy(true);
      byId('reply-preview-panel').setAttribute('aria-busy', 'true');
      byId('reply-execution-state').textContent = 'Checking the selected outcome against durable provider evidence…';
      try {
        const result = await call(
          '/v1/candidate/communications/reply-drafts/reconcile',
          {method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
              schema_version: 1, reply_id: preview.reply_id,
              state_version: preview.state_version,
              action_fingerprint: preview.action_fingerprint,
              delivered, confirm_outcome: true,
            })},
          'Reconciliation result is uncertain. Refresh the durable execution status.',
          true,
        );
        if (generation !== replyPreviewGeneration) return;
        if (delivered) {
          if (!validReplyExecution(result) ||
              result.reply_id !== preview.reply_id ||
              result.parent_message_id !== preview.parent_message_id ||
              result.state_version !== preview.state_version ||
              result.action_fingerprint !== preview.action_fingerprint ||
              result.status !== 'delivered') {
            throw new Error('Invalid delivered reconciliation response.');
          }
          renderReplyPreview({...preview, reply: result.reply});
          renderReplyExecution(result);
          byId('reply-preview-state').textContent =
            'Provider evidence confirmed delivery in the no-network sandbox.';
        } else {
          if (!exactCommunicationObject(result, ['schema_version', 'status', 'preview']) ||
              result.schema_version !== 1 || result.status !== 'reapproval_required' ||
              !validCommunicationPreview(result.preview) ||
              result.preview.reply_id !== preview.reply_id ||
              result.preview.state_version !== preview.state_version + 1 ||
              result.preview.status !== 'draft' ||
              result.preview.action_fingerprint !== preview.action_fingerprint) {
            throw new Error('Invalid no-delivery reconciliation response.');
          }
          renderReplyPreview(result.preview);
          byId('reply-preview-state').textContent =
            'Provider evidence confirmed no delivery. Review the exact reply and record a fresh approval before retrying.';
        }
      } finally {
        communicationWriteInFlight = false;
        setCommunicationWriteBusy(false);
        byId('reply-preview-panel').setAttribute('aria-busy', 'false');
      }
    }
    byId('import-message').addEventListener('click', () => guarded(importSyntheticMessage, true));
    byId('list-messages').addEventListener('click', () => guarded(() => loadMessages(), true));
    byId('next-messages').addEventListener('click', () => guarded(() =>
      nextMessageCursor === null ? Promise.resolve() : loadMessages(nextMessageCursor), true));
    byId('create-reply-draft').addEventListener('click', () => guarded(createReplyDraft, true));
    byId('load-reply-preview').addEventListener('click', () => guarded(() => loadReplyPreview(), true));
    byId('approve-reply-preview').addEventListener('click', () => guarded(approveReplyPreview, true));
    byId('reply-approval-confirm').addEventListener('change', () =>
      setCommunicationWriteBusy(communicationWriteInFlight));
    byId('reply-send-confirm').addEventListener('change', () =>
      setCommunicationWriteBusy(communicationWriteInFlight));
    byId('reply-reconcile-confirm').addEventListener('change', () =>
      setCommunicationWriteBusy(communicationWriteInFlight));
    byId('execute-reply').addEventListener('click', () => guarded(executeReplyPreview, true));
    byId('refresh-reply-execution').addEventListener('click', () => guarded(async () => {
      if (!selectedReplyPreview) throw new Error('Load the exact approved reply first.');
      await refreshReplyExecution(selectedReplyPreview);
    }, true));
    byId('confirm-reply-delivered').addEventListener('click', () =>
      guarded(() => reconcileReplyExecution(true), true));
    byId('confirm-reply-not-delivered').addEventListener('click', () =>
      guarded(() => reconcileReplyExecution(false), true));
    byId('token').addEventListener('input', clearCommunications);
  </script>
</body>
</html>
"""
