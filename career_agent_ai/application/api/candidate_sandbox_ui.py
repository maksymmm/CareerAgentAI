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
    <fieldset id="pending-schedule-action-panel" tabindex="-1" aria-busy="false">
      <legend id="pending-schedule-action-title">Pending calendar action recovery</legend>
      <p id="pending-schedule-action-state" role="status">Select an event before checking for a pending calendar action.</p>
      <button id="load-pending-schedule-action" type="button" disabled>Check pending calendar action</button>
      <pre id="pending-schedule-action" role="region" aria-labelledby="pending-schedule-action-title" aria-busy="false"></pre>
      <p class="muted">Discovery is read-only. It does not attest provider evidence, reconcile, retry, or execute a calendar action.</p>
    </fieldset>
    <fieldset id="calendar-decision-panel" tabindex="-1" aria-busy="false">
      <legend>Candidate calendar decision</legend>
      <p id="calendar-decision-state" role="status">Select an event and review its current version before deciding.</p>
      <label class="attestation"><input id="calendar-decision-confirm" type="checkbox" disabled> I explicitly approve this exact calendar action for the displayed event version.</label>
      <div class="actions">
        <button id="calendar-accept" type="button" disabled>Accept interview</button>
        <button id="calendar-decline" type="button" disabled>Decline interview</button>
      </div>
      <label>Replacement start (ISO-8601 with explicit UTC offset)
        <input id="calendar-start-at" type="text" autocomplete="off" placeholder="2026-12-10T10:00:00+01:00" disabled>
      </label>
      <label>Replacement end (ISO-8601 with explicit UTC offset; optional)
        <input id="calendar-end-at" type="text" autocomplete="off" placeholder="2026-12-10T11:00:00+01:00" disabled>
      </label>
      <label>Time zone (IANA name)
        <input id="calendar-timezone-name" type="text" autocomplete="off" placeholder="Europe/Berlin" disabled>
      </label>
      <button id="calendar-reschedule" type="button" disabled>Request reschedule</button>
      <button id="calendar-retry-pending" type="button" disabled>Retry same prepared action</button>
    </fieldset>
    <fieldset id="calendar-reconciliation-panel" tabindex="-1" aria-busy="false">
      <legend>Pending calendar action reconciliation</legend>
      <p id="calendar-reconciliation-state" role="status">No unresolved calendar action is selected.</p>
      <label class="attestation"><input id="calendar-reconciliation-confirm" type="checkbox" disabled> I independently checked the calendar provider outcome for this exact pending action.</label>
      <div class="actions">
        <button id="calendar-reconcile-completed" type="button" disabled>Confirm provider action completed</button>
        <button id="calendar-reconcile-not-completed" type="button" disabled>Confirm no provider action occurred</button>
      </div>
      <p class="muted">The server independently verifies PRESENT or ABSENT evidence from its local sandbox provider. Unknown evidence remains blocked; this panel never executes or retries a provider action.</p>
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
    let pendingScheduleActionGeneration = 0;
    let pendingScheduleActionInFlight = false;
    let selectedEventSnapshot = null;
    let pendingScheduleActionProjection = null;
    let pendingScheduleActionUnavailable = false;
    let calendarDecisionInFlight = false;
    let calendarReconciliationInFlight = false;
    let calendarReconciliationNotice = null;
    let calendarDecisionNotice = null;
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
    function calendarInstantMicros(value, zoneName) {
      if (typeof value !== 'string' || !timezoneName(zoneName)) return null;
      const match = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2}(?:\.\d{6})?)([+-](?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?)$/.exec(value);
      if (!match || !calendarDate(match[1]) || !localTime(match[2]) || !utcOffset(match[3])) return null;
      const micros = localEpoch(match[1], match[2], match[3]);
      return timezoneMatches(zoneName, micros, match[1], match[2]) ? micros : null;
    }
    function calendarRescheduleTarget() {
      const startAt = byId('calendar-start-at').value;
      const endAt = byId('calendar-end-at').value;
      const zoneName = byId('calendar-timezone-name').value;
      const startMicros = calendarInstantMicros(startAt, zoneName);
      const endMicros = endAt === '' ? null : calendarInstantMicros(endAt, zoneName);
      if (startMicros === null || (endAt !== '' && (endMicros === null || endMicros <= startMicros))) {
        throw new Error('Enter valid replacement timestamps with explicit offsets matching the IANA time zone.');
      }
      return {start_at: startAt, end_at: endAt === '' ? null : endAt, timezone_name: zoneName};
    }
    function updateCalendarDecisionControls() {
      const snapshot = selectedEventSnapshot;
      const pending = pendingScheduleActionProjection;
      const busy = calendarDecisionInFlight || calendarReconciliationInFlight || pendingScheduleActionInFlight;
      const retryPrepared = !!pending && pending.operation_status === 'prepared' &&
        pending.state_relation === 'source';
      const noPending = !!snapshot && !pending && !pendingScheduleActionUnavailable;
      const selectable = noPending || retryPrepared;
      const confirmed = byId('calendar-decision-confirm').checked;
      const status = snapshot ? snapshot.status : null;
      const canAcceptDecline = ['proposed', 'reschedule_requested'].includes(status);
      const canReschedule = ['proposed', 'accepted', 'reschedule_requested'].includes(status);
      byId('calendar-decision-confirm').disabled = !selectable || busy;
      byId('calendar-accept').disabled = !noPending || !confirmed || !canAcceptDecline || busy;
      byId('calendar-decline').disabled = !noPending || !confirmed || !canAcceptDecline || busy;
      for (const id of ['calendar-start-at', 'calendar-end-at', 'calendar-timezone-name']) {
        byId(id).disabled = !noPending || !canReschedule || busy;
      }
      let targetValid = false;
      if (noPending && canReschedule) {
        try { calendarRescheduleTarget(); targetValid = true; } catch (error) { targetValid = false; }
      }
      byId('calendar-reschedule').disabled = !noPending || !confirmed || !canReschedule || !targetValid || busy;
      byId('calendar-retry-pending').disabled = !retryPrepared || !confirmed || busy;
      byId('calendar-decision-panel').setAttribute('aria-busy', calendarDecisionInFlight ? 'true' : 'false');
      if (calendarDecisionNotice) {
        byId('calendar-decision-state').textContent = calendarDecisionNotice;
      } else if (!snapshot) {
        byId('calendar-decision-state').textContent = 'Select an event and review its current version before deciding.';
      } else if (pendingScheduleActionUnavailable) {
        byId('calendar-decision-state').textContent = 'Pending action state is unavailable. New calendar decisions are blocked until it can be verified.';
      } else if (pending && pending.operation_status === 'prepared') {
        byId('calendar-decision-state').textContent = 'A prepared action is awaiting a fresh explicit confirmation. Only the exact same action can be retried.';
      } else if (pending) {
        byId('calendar-decision-state').textContent = 'A calendar action is pending. New decisions are blocked until provider evidence is reconciled.';
      } else {
        byId('calendar-decision-state').textContent = 'Review the displayed event version, then explicitly confirm one action.';
      }
    }
    function updateCalendarReconciliationControls() {
      const pending = pendingScheduleActionProjection;
      const available = !!pending && pending.operation_status === 'reconciliation_required';
      const busy = calendarDecisionInFlight || calendarReconciliationInFlight || pendingScheduleActionInFlight;
      const checked = byId('calendar-reconciliation-confirm').checked;
      byId('calendar-reconciliation-confirm').disabled = !available || busy;
      byId('calendar-reconcile-completed').disabled = !available || !checked || busy;
      byId('calendar-reconcile-not-completed').disabled =
        !available || !checked || pending.state_relation === 'applied' || busy;
      byId('calendar-reconciliation-panel').setAttribute('aria-busy', calendarReconciliationInFlight ? 'true' : 'false');
      if (calendarReconciliationNotice) {
        byId('calendar-reconciliation-state').textContent = calendarReconciliationNotice;
      } else if (!pending) {
        byId('calendar-reconciliation-state').textContent = 'No unresolved calendar action is selected.';
      } else if (pending.operation_status === 'reconciliation_required') {
        byId('calendar-reconciliation-state').textContent =
          pending.state_relation === 'applied'
            ? 'The event transition is already present. Only positive provider evidence can complete reconciliation.'
            : 'The provider outcome is ambiguous. Verify the provider outcome before recording either result.';
      } else if (pending.operation_status === 'in_progress') {
        byId('calendar-reconciliation-state').textContent = 'The provider operation is still in progress. Do not retry; recheck its status later.';
      } else {
        byId('calendar-reconciliation-state').textContent = 'No-effect was verified or the operation is still prepared. A fresh confirmation is required to retry the same action.';
      }
    }
    function clearPendingScheduleAction() {
      pendingScheduleActionGeneration += 1;
      pendingScheduleActionInFlight = false;
      pendingScheduleActionProjection = null;
      pendingScheduleActionUnavailable = false;
      calendarReconciliationNotice = null;
      byId('calendar-decision-confirm').checked = false;
      byId('calendar-reconciliation-confirm').checked = false;
      byId('load-pending-schedule-action').disabled = true;
      byId('pending-schedule-action-panel').setAttribute('aria-busy', 'false');
      byId('pending-schedule-action').setAttribute('aria-busy', 'false');
      byId('pending-schedule-action').textContent = '';
      byId('pending-schedule-action-state').textContent =
        'Select an event before checking for a pending calendar action.';
      updateCalendarDecisionControls();
      updateCalendarReconciliationControls();
    }
    function clearEventDetail() {
      if (eventDetailTrigger && eventDetailTrigger.isConnected) eventDetailTrigger.disabled = false;
      eventDetailTrigger = null;
      eventDetailGeneration += 1;
      selectedEventId = null;
      selectedEventVersion = null;
      selectedEventSnapshot = null;
      calendarDecisionNotice = null;
      clearPendingScheduleAction();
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
        selectedEventSnapshot = snapshot;
        eventVersionFloorId = identifier;
        eventVersionFloor = snapshot.state_version;
        byId('calendar-timezone-name').value = snapshot.timezone_name;
        byId('calendar-start-at').value = '';
        byId('calendar-end-at').value = '';
        byId('calendar-decision-confirm').checked = false;
        byId('calendar-reconciliation-confirm').checked = false;
        byId('event-detail').textContent = JSON.stringify(snapshot, null, 2);
        byId('event-detail-state').textContent = 'Read-only event detail.';
        byId('load-pending-schedule-action').disabled = false;
        byId('pending-schedule-action-state').textContent =
          'Event loaded. Checking durable calendar action state…';
        updateCalendarDecisionControls();
        await loadPendingScheduleAction();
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
    async function loadPendingScheduleAction() {
      const identifier = selectedEventId;
      const version = selectedEventVersion;
      if (identifier === null || !Number.isSafeInteger(version)) {
        throw new Error('Load an event before checking its pending calendar action.');
      }
      if (pendingScheduleActionInFlight) return;
      const generation = ++pendingScheduleActionGeneration;
      pendingScheduleActionInFlight = true;
      pendingScheduleActionProjection = null;
      pendingScheduleActionUnavailable = true;
      calendarReconciliationNotice = null;
      byId('calendar-decision-confirm').checked = false;
      byId('calendar-reconciliation-confirm').checked = false;
      updateCalendarDecisionControls();
      updateCalendarReconciliationControls();
      byId('load-pending-schedule-action').disabled = true;
      byId('pending-schedule-action-panel').setAttribute('aria-busy', 'true');
      byId('pending-schedule-action').setAttribute('aria-busy', 'true');
      byId('pending-schedule-action-state').textContent = 'Checking durable calendar action state…';
      byId('pending-schedule-action').textContent = '';
      try {
        const result = await call(
          '/v1/candidate/schedule-action?event_id=' + encodeURIComponent(identifier),
          {}, 'Pending calendar action request failed.', true
        );
        if (generation !== pendingScheduleActionGeneration ||
            identifier !== selectedEventId || version !== selectedEventVersion) return;
        const exactKeys = (value, expected) => value && typeof value === 'object' &&
          !Array.isArray(value) && Object.keys(value).length === expected.length &&
          expected.every(key => Object.hasOwn(value, key));
        if (exactKeys(result, ['schema_version', 'outcome']) &&
            result.schema_version === 1 && result.outcome === 'none') {
          pendingScheduleActionProjection = null;
          pendingScheduleActionUnavailable = false;
          byId('calendar-reconciliation-confirm').checked = false;
          byId('pending-schedule-action').textContent =
            JSON.stringify({outcome: 'none'}, null, 2);
          byId('pending-schedule-action-state').textContent =
            'No pending calendar action was found for this event.';
          updateCalendarDecisionControls();
          updateCalendarReconciliationControls();
          return;
        }
        const fields = [
          'schema_version', 'outcome', 'event_id', 'action', 'operation_status',
          'source_state_version', 'current_state_version', 'event_status',
          'state_relation', 'target'
        ];
        if (!exactKeys(result, fields) || result.schema_version !== 1 ||
            result.outcome !== 'pending' || result.event_id !== identifier ||
            !['accept', 'decline', 'reschedule'].includes(result.action) ||
            !['prepared', 'in_progress', 'reconciliation_required'].includes(result.operation_status) ||
            !Number.isSafeInteger(result.source_state_version) || result.source_state_version < 1 ||
            !Number.isSafeInteger(result.current_state_version) || result.current_state_version < 1 ||
            !['proposed', 'accepted', 'declined', 'reschedule_requested', 'cancelled'].includes(result.event_status) ||
            !['source', 'applied'].includes(result.state_relation) ||
            (result.state_relation === 'source' &&
              result.current_state_version !== result.source_state_version) ||
            (result.state_relation === 'applied' &&
              result.current_state_version !== result.source_state_version + 1) ||
            (result.operation_status === 'prepared' && result.state_relation !== 'source')) {
          throw new Error('Invalid pending calendar action projection.');
        }
        const selectedSnapshot = JSON.parse(byId('event-detail').textContent);
        if (!selectedSnapshot || selectedSnapshot.state_version !== version ||
            result.current_state_version !== version || selectedSnapshot.status !== result.event_status) {
          throw new Error('The event changed after it was loaded.');
        }
        const targetInstant = value => typeof value === 'string' && value.length <= 40 &&
          /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?[+-](?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?$/.test(value) &&
          Number.isFinite(Date.parse(value));
        if (result.action === 'reschedule') {
          if (!exactKeys(result.target, ['start_at', 'end_at', 'timezone_name']) ||
              !targetInstant(result.target.start_at) ||
              !(result.target.end_at === null ||
                (targetInstant(result.target.end_at) &&
                  Date.parse(result.target.end_at) > Date.parse(result.target.start_at))) ||
              !timezoneName(result.target.timezone_name)) {
            throw new Error('Invalid pending reschedule target.');
          }
        } else if (result.target !== null) {
          throw new Error('Unexpected pending calendar target.');
        }
        if (result.state_relation === 'source') {
          const allowed = result.action === 'reschedule'
            ? ['proposed', 'accepted', 'reschedule_requested']
            : ['proposed', 'reschedule_requested'];
          if (!allowed.includes(result.event_status)) {
            throw new Error('Invalid pending calendar source state.');
          }
        } else {
          const appliedStatus = {
            accept: 'accepted', decline: 'declined', reschedule: 'reschedule_requested'
          }[result.action];
          if (result.event_status !== appliedStatus) {
            throw new Error('Invalid applied calendar state.');
          }
        }
        if (result.state_relation === 'applied' && result.action === 'reschedule' &&
            (result.target.start_at !== selectedSnapshot.start_at ||
             result.target.end_at !== selectedSnapshot.end_at ||
             result.target.timezone_name !== selectedSnapshot.timezone_name)) {
          throw new Error('Applied reschedule target does not match the selected event.');
        }
        pendingScheduleActionProjection = result;
        pendingScheduleActionUnavailable = false;
        byId('calendar-reconciliation-confirm').checked = false;
        const summary = {
          action: result.action,
          operation_status: result.operation_status,
          source_state_version: result.source_state_version,
          current_state_version: result.current_state_version,
          event_status: result.event_status,
          state_relation: result.state_relation,
          target: result.target
        };
        byId('pending-schedule-action').textContent = JSON.stringify(summary, null, 2);
        updateCalendarDecisionControls();
        updateCalendarReconciliationControls();
        byId('pending-schedule-action-state').textContent =
          'Pending calendar action found. This is read-only discovery; no provider action or retry was performed.';
      } catch (error) {
        if (generation === pendingScheduleActionGeneration) {
          pendingScheduleActionProjection = null;
          pendingScheduleActionUnavailable = true;
          byId('calendar-decision-confirm').checked = false;
          byId('calendar-reconciliation-confirm').checked = false;
          byId('pending-schedule-action').textContent = '';
          byId('pending-schedule-action-state').textContent =
            'Pending calendar action unavailable. New decisions remain blocked until the durable state can be verified.';
          updateCalendarDecisionControls();
          updateCalendarReconciliationControls();
        }
        return null;
      } finally {
        if (generation === pendingScheduleActionGeneration) {
          pendingScheduleActionInFlight = false;
          byId('load-pending-schedule-action').disabled = selectedEventId === null;
          byId('pending-schedule-action-panel').setAttribute('aria-busy', 'false');
          byId('pending-schedule-action').setAttribute('aria-busy', 'false');
          updateCalendarDecisionControls();
          updateCalendarReconciliationControls();
        }
      }
    }
    async function submitCalendarDecision(decision, retryProjection = null, trigger = null) {
      if (calendarDecisionInFlight || calendarReconciliationInFlight) return;
      if (!selectedEventSnapshot || selectedEventId === null || selectedEventVersion === null) {
        throw new Error('Load an owned event before deciding.');
      }
      if (!byId('calendar-decision-confirm').checked) {
        throw new Error('Explicit confirmation is required.');
      }
      const identifier = selectedEventId;
      const snapshot = selectedEventSnapshot;
      const version = retryProjection ? retryProjection.source_state_version : selectedEventVersion;
      const action = retryProjection ? retryProjection.action : decision;
      const request = {
        schema_version: 1,
        event_id: identifier,
        state_version: version,
        decision: action,
        confirm: true
      };
      if (action === 'reschedule') {
        if (retryProjection) {
          request.start_at = retryProjection.target.start_at;
          request.end_at = retryProjection.target.end_at;
          request.timezone_name = retryProjection.target.timezone_name;
        } else {
          Object.assign(request, calendarRescheduleTarget());
        }
      }
      calendarDecisionInFlight = true;
      byId('calendar-decision-confirm').checked = false;
      updateCalendarDecisionControls();
      byId('calendar-decision-state').textContent = 'Submitting the candidate-approved calendar action…';
      const button = trigger || byId('calendar-accept');
      try {
        const result = await call(
          '/v1/candidate/schedule-event/decision',
          {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(request)},
          'Calendar decision request failed.', true
        );
        const exactKeys = (value, expected) => value && typeof value === 'object' &&
          !Array.isArray(value) && Object.keys(value).length === expected.length &&
          expected.every(key => Object.hasOwn(value, key));
        if (!exactKeys(result, ['schema_version', 'outcome']) || result.schema_version !== 1) {
          throw new Error('Invalid calendar decision response.');
        }
        if (result.outcome === 'completed') {
          await loadEventDetail(identifier, version + 1, button);
          byId('calendar-decision-state').textContent = 'Calendar action completed. Review the refreshed event snapshot.';
        } else if (result.outcome === 'reconciliation_required') {
          byId('calendar-decision-state').textContent =
            'Provider outcome is ambiguous. No new action is available until provider evidence is reconciled.';
          await loadPendingScheduleAction();
        } else {
          throw new Error('Invalid calendar decision outcome.');
        }
      } catch (error) {
        if (error.status === 409) {
          clearEventDetail();
          calendarDecisionNotice = 'Stale or conflicting decision rejected.';
          byId('event-detail-state').textContent =
            'The event changed or another action won. Reload the event list and review the latest snapshot before deciding again.';
          byId('calendar-decision-state').textContent = calendarDecisionNotice;
        } else if (error.status === 502 && error.code === 'calendar_action_failed') {
          await loadEventDetail(identifier, version, button);
          byId('calendar-decision-state').textContent =
            'The sandbox provider confirmed no effect. Review the refreshed event and explicitly confirm before retrying.';
        } else {
          pendingScheduleActionUnavailable = true;
          pendingScheduleActionProjection = null;
          updateCalendarDecisionControls();
          byId('calendar-decision-state').textContent =
            'The result is uncertain. New decisions are blocked while the durable action state is checked.';
          await loadPendingScheduleAction();
        }
        throw error;
      } finally {
        calendarDecisionInFlight = false;
        updateCalendarDecisionControls();
        updateCalendarReconciliationControls();
      }
    }
    async function reconcileCalendarDecision(completed) {
      const pending = pendingScheduleActionProjection;
      if (!pending || pending.operation_status !== 'reconciliation_required' ||
          selectedEventId === null || selectedEventVersion === null) {
        throw new Error('No reconcilable calendar action is selected.');
      }
      if (!byId('calendar-reconciliation-confirm').checked) {
        throw new Error('Independent provider-outcome confirmation is required.');
      }
      if (!completed && pending.state_relation === 'applied') {
        throw new Error('The event transition is already applied; only positive reconciliation is allowed.');
      }
      if (calendarDecisionInFlight || calendarReconciliationInFlight) return;
      const identifier = selectedEventId;
      const currentVersion = selectedEventVersion;
      const request = {
        schema_version: 1,
        event_id: identifier,
        state_version: pending.source_state_version,
        decision: pending.action,
        confirm: true,
        completed
      };
      if (pending.action === 'reschedule') {
        request.start_at = pending.target.start_at;
        request.end_at = pending.target.end_at;
        request.timezone_name = pending.target.timezone_name;
      }
      calendarReconciliationInFlight = true;
      byId('calendar-reconciliation-confirm').checked = false;
      updateCalendarDecisionControls();
      updateCalendarReconciliationControls();
      byId('calendar-reconciliation-state').textContent = 'Verifying the exact pending action against sandbox provider evidence…';
      try {
        const result = await call(
          '/v1/candidate/schedule-action/reconcile',
          {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(request)},
          'Calendar reconciliation request failed.', true
        );
        if (!result || typeof result !== 'object' || Array.isArray(result) ||
            Object.keys(result).length !== 2 || result.schema_version !== 1 ||
            !['completed', 'not_completed'].includes(result.outcome) ||
            result.outcome !== (completed ? 'completed' : 'not_completed')) {
          throw new Error('Invalid calendar reconciliation response.');
        }
        const minimumVersion = completed
          ? Math.max(currentVersion, pending.source_state_version + 1)
          : currentVersion;
        await loadEventDetail(identifier, minimumVersion, byId('load-pending-schedule-action'));
        calendarReconciliationNotice = completed
          ? 'Provider completion was verified and the event snapshot was refreshed.'
          : 'Provider absence was verified. The same action is prepared for a fresh explicit retry.';
      } catch (error) {
        byId('calendar-reconciliation-confirm').checked = false;
        byId('calendar-reconciliation-state').textContent =
          error.status === 409
            ? 'Provider evidence is inconclusive or the event changed. No action was retried; recheck the pending state later.'
            : 'Reconciliation result is uncertain. Keep decisions blocked and recheck the pending state.';
        await loadPendingScheduleAction();
        throw error;
      } finally {
        calendarReconciliationInFlight = false;
        updateCalendarDecisionControls();
        updateCalendarReconciliationControls();
      }
    }
    byId('calendar-decision-confirm').addEventListener('change', () => {
      updateCalendarDecisionControls();
    });
    byId('calendar-reconciliation-confirm').addEventListener('change', () => {
      updateCalendarReconciliationControls();
    });
    for (const id of ['calendar-start-at', 'calendar-end-at', 'calendar-timezone-name']) {
      byId(id).addEventListener('input', () => {
        byId('calendar-decision-confirm').checked = false;
        updateCalendarDecisionControls();
      });
    }
    byId('calendar-accept').addEventListener('click', () =>
      guarded(() => submitCalendarDecision('accept', null, byId('calendar-accept')), true));
    byId('calendar-decline').addEventListener('click', () =>
      guarded(() => submitCalendarDecision('decline', null, byId('calendar-decline')), true));
    byId('calendar-reschedule').addEventListener('click', () =>
      guarded(() => submitCalendarDecision('reschedule', null, byId('calendar-reschedule')), true));
    byId('calendar-retry-pending').addEventListener('click', () =>
      guarded(() => submitCalendarDecision(null, pendingScheduleActionProjection, byId('calendar-retry-pending')), true));
    byId('calendar-reconcile-completed').addEventListener('click', () =>
      guarded(() => reconcileCalendarDecision(true), true));
    byId('calendar-reconcile-not-completed').addEventListener('click', () =>
      guarded(() => reconcileCalendarDecision(false), true));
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
    byId('load-pending-schedule-action').addEventListener('click', () =>
      guarded(() => loadPendingScheduleAction(), true));
    byId('calendar-retry-pending').disabled = true;
    byId('calendar-reconciliation-confirm').checked = false;
    byId('token').addEventListener('input', clearEvents);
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
      clearEvents(); clearApplications(); clearRunList(); invalidateInputContext();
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
  </script>
</body>
</html>
"""
