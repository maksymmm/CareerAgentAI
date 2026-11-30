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
    <a href="#withdrawal-recovery-title">Withdrawal recoveries</a>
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
    <h3 id="withdrawal-recovery-title" tabindex="-1">Employer withdrawals needing attention</h3>
    <button id="list-withdrawal-recoveries" type="button">Load pending employer withdrawals</button>
    <ul id="withdrawal-recovery-items" aria-label="My employer-withdrawal recoveries" aria-busy="false"></ul>
    <p id="withdrawal-recovery-state" role="status"></p>
    <button id="next-withdrawal-recoveries" type="button" disabled>Next withdrawal recovery page</button>
    <p class="muted">This read-only inbox never calls a provider. Selecting an item reloads the owned application; a fresh explicit approval is still required before the sandbox workflow can reconcile or complete it.</p>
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
    <fieldset id="employer-withdrawal-panel" disabled aria-busy="false">
      <legend>Employer-side application withdrawal (sandbox)</legend>
      <p id="employer-withdrawal-state" role="status">Select an eligible application and inspect its current state before considering a separate employer-side withdrawal.</p>
      <label class="attestation"><input id="confirm-employer-withdrawal" type="checkbox" disabled> I explicitly approve the employer-side withdrawal for the selected application version.</label>
      <div class="actions">
        <button id="withdraw-employer" type="button" disabled>Confirm employer-side withdrawal</button>
      </div>
      <p class="muted">This is separate from a tracker-only status change. It invokes only the local no-network SQLite sandbox provider; it does not contact an employer. A stale version or unconfirmed provider result requires a fresh read and explicit approval.</p>
    </fieldset>
    <p class="muted">Application snapshots and history are read-only. Employer-side withdrawal is a separate, explicitly approved sandbox action above.</p>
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
    let withdrawalRecoveryGeneration = 0;
    let nextWithdrawalRecoveryCursor = null;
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
    let selectedApplicationStatus = null;
    let employerWithdrawalInFlight = false;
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
      selectedApplicationStatus = null;
      byId('load-application-history').disabled = true;
      byId('employer-withdrawal-panel').disabled = true;
      byId('employer-withdrawal-panel').setAttribute('aria-busy', 'false');
      byId('confirm-employer-withdrawal').checked = false;
      byId('confirm-employer-withdrawal').disabled = true;
      byId('withdraw-employer').disabled = true;
      byId('employer-withdrawal-state').textContent = '';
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
        selectedApplicationStatus = item.status;
        applicationVersionFloorId = applicationId;
        applicationVersionFloor = item.state_version;
        byId('load-application-history').disabled = false;
        const employerWithdrawable = ['applied', 'interview', 'offer'].includes(item.status);
        byId('employer-withdrawal-panel').disabled = !employerWithdrawable;
        byId('confirm-employer-withdrawal').checked = false;
        byId('confirm-employer-withdrawal').disabled = !employerWithdrawable;
        byId('withdraw-employer').disabled = true;
        byId('employer-withdrawal-state').textContent = employerWithdrawable
          ? 'Eligible application status. The server still requires a durable provider-backed submission and the exact displayed version.'
          : 'Employer-side withdrawal is unavailable for this application status.';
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
        const applicationVersionAdvanced = selectedApplicationVersion !== null &&
          history.state_version > selectedApplicationVersion;
        selectedApplicationVersion = history.state_version;
        applicationVersionFloorId = applicationId;
        applicationVersionFloor = history.state_version;
        if (applicationVersionAdvanced) {
          // A checkbox attestation belongs to the exact detail version the
          // candidate inspected. A newer history version invalidates it.
          selectedApplicationStatus = null;
          byId('employer-withdrawal-panel').disabled = true;
          byId('confirm-employer-withdrawal').checked = false;
          byId('confirm-employer-withdrawal').disabled = true;
          byId('withdraw-employer').disabled = true;
          byId('application-detail-state').textContent =
            'A newer application version was observed in history. Reload application detail before any action.';
          byId('employer-withdrawal-state').textContent =
            'A newer version was observed after the detail was displayed. Reload the application detail and explicitly approve that version.';
        }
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
    byId('confirm-employer-withdrawal').addEventListener('change', () => {
      const eligible = selectedApplicationId !== null &&
        Number.isSafeInteger(selectedApplicationVersion) &&
        ['applied', 'interview', 'offer'].includes(selectedApplicationStatus);
      byId('withdraw-employer').disabled = employerWithdrawalInFlight ||
        !eligible || !byId('confirm-employer-withdrawal').checked;
    });
    async function withdrawEmployerApplication() {
      if (employerWithdrawalInFlight) return;
      const applicationId = selectedApplicationId;
      const stateVersion = selectedApplicationVersion;
      if (applicationId === null || !Number.isSafeInteger(stateVersion) ||
          !['applied', 'interview', 'offer'].includes(selectedApplicationStatus) ||
          !byId('confirm-employer-withdrawal').checked) {
        throw new Error('Select an eligible application and explicitly confirm employer-side withdrawal.');
      }
      employerWithdrawalInFlight = true;
      clearWithdrawalRecoveries();
      let providerConfirmed = false;
      byId('employer-withdrawal-panel').setAttribute('aria-busy', 'true');
      byId('confirm-employer-withdrawal').disabled = true;
      byId('withdraw-employer').disabled = true;
      byId('list-applications').disabled = true;
      byId('next-applications').disabled = true;
      byId('application-status').disabled = true;
      byId('load-application-history').disabled = true;
      byId('owned-applications').querySelectorAll('button').forEach(button => {
        button.disabled = true;
      });
      byId('employer-withdrawal-state').textContent =
        'Submitting the explicitly approved sandbox withdrawal…';
      try {
        const result = await call('/v1/candidate/application/withdraw-employer', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({
            schema_version: 1,
            application_id: applicationId,
            state_version: stateVersion,
            confirm_employer_withdrawal: true,
          }),
        }, 'Employer-side withdrawal request failed.', true);
        const responseFields = [
          'application_id', 'status', 'state_version', 'updated_at', 'provider_status',
        ];
        if (!result || typeof result !== 'object' || Array.isArray(result) ||
            Object.keys(result).length !== responseFields.length ||
            !responseFields.every(field => Object.hasOwn(result, field)) ||
            result.application_id !== applicationId ||
            result.status !== 'withdrawn' ||
            result.state_version !== stateVersion + 1 ||
            typeof result.updated_at !== 'string' || result.updated_at.length > 64 ||
            !Number.isFinite(Date.parse(result.updated_at)) ||
            result.provider_status !== 'confirmed') {
          throw new Error('Invalid employer-side withdrawal response.');
        }
        providerConfirmed = true;
        await loadApplications();
        byId('applications-state').textContent =
          'Employer-side withdrawal confirmed by the sandbox provider. Review the refreshed application status.';
      } catch (error) {
        clearApplications();
        byId('application-detail-state').textContent =
          providerConfirmed
            ? 'The provider confirmed withdrawal, but the refreshed tracker could not be loaded. Reload before taking further action.'
            : 'Employer-side withdrawal was not confirmed. Reload the application tracker before taking any further action.';
        byId('employer-withdrawal-state').textContent =
          providerConfirmed
            ? 'Provider confirmation was received. Refresh the application list to verify the durable tracker state.'
            : error.status === 409
              ? 'The application version or provider evidence changed. No automatic retry was made; reload and review the current application before another explicit request.'
              : 'The provider result may be uncertain. No automatic retry was made; reload the application tracker and reconcile before acting again.';
        byId('applications-state').textContent =
          providerConfirmed
            ? 'Withdrawal was confirmed, but the tracker refresh failed. Load the application list again.'
            : 'Withdrawal was not confirmed. Reload the application list and review the current version.';
        throw error;
      } finally {
        employerWithdrawalInFlight = false;
        byId('employer-withdrawal-panel').setAttribute('aria-busy', 'false');
        byId('application-status').disabled = false;
        byId('list-applications').disabled = false;
        byId('next-applications').disabled = nextApplicationCursor === null;
        byId('owned-applications').querySelectorAll('button').forEach(button => {
          button.disabled = false;
        });
      }
    }
    byId('withdraw-employer').addEventListener(
      'click', () => guarded(withdrawEmployerApplication, true));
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
    function clearWithdrawalRecoveries() {
      withdrawalRecoveryGeneration += 1;
      nextWithdrawalRecoveryCursor = null;
      byId('list-withdrawal-recoveries').disabled = false;
      byId('withdrawal-recovery-items').setAttribute('aria-busy', 'false');
      byId('withdrawal-recovery-items').replaceChildren();
      byId('withdrawal-recovery-state').textContent = '';
      byId('next-withdrawal-recoveries').disabled = true;
    }
    async function loadWithdrawalRecoveries(after = null) {
      clearWithdrawalRecoveries();
      const generation = withdrawalRecoveryGeneration;
      byId('list-withdrawal-recoveries').disabled = true;
      byId('withdrawal-recovery-items').setAttribute('aria-busy', 'true');
      byId('withdrawal-recovery-state').textContent = 'Loading…';
      try {
        const page = await call('/v1/candidate/withdrawal-recoveries?limit=25' +
          (after === null ? '' : '&after=' + encodeURIComponent(after)), {},
          'Withdrawal recovery request failed.', true);
        if (generation !== withdrawalRecoveryGeneration) return;
        const identifier = value => typeof value === 'string' &&
          Array.from(value).length >= 1 && Array.from(value).length <= 200;
        const parseRecoveryCursor = value => {
          if (typeof value !== 'string' || Array.from(value).length > 256) return null;
          const parts = value.split('.', 4);
          if (parts.length !== 4 || parts[0] !== 'v1' ||
              !/^(?:0|[1-9][0-9]{0,18})$/.test(parts[1]) ||
              !/^[0-9a-f]{16}$/.test(parts[2]) || !identifier(parts[3])) return null;
          return {applicationId: parts[3]};
        };
        const compareIdentifiers = (left, right) => {
          const leftScalars = Array.from(left, character => character.codePointAt(0));
          const rightScalars = Array.from(right, character => character.codePointAt(0));
          for (let index = 0; index < Math.min(leftScalars.length, rightScalars.length); index += 1) {
            if (leftScalars[index] !== rightScalars[index]) return leftScalars[index] - rightScalars[index];
          }
          return leftScalars.length - rightScalars.length;
        };
        const statuses = ['prepared', 'in_progress', 'failed', 'reconciliation_required', 'succeeded'];
        const exactItem = item => item && typeof item === 'object' && !Array.isArray(item) &&
          Object.keys(item).length === 6 &&
          ['application_id', 'state_version', 'application_status', 'operation_status',
            'action_kind', 'updated_at'].every(key => Object.hasOwn(item, key)) &&
          identifier(item.application_id) && Number.isSafeInteger(item.state_version) &&
          item.state_version >= 1 &&
          ['applied', 'interview', 'offer'].includes(item.application_status) &&
          statuses.includes(item.operation_status) &&
          item.action_kind === 'employer_withdrawal' &&
          typeof item.updated_at === 'string' && item.updated_at.length <= 64 &&
          Number.isFinite(Date.parse(item.updated_at)) &&
          /(?:Z|[+-]\d{2}:\d{2})$/.test(item.updated_at);
        const previousCursor = after === null ? null : parseRecoveryCursor(after);
        const nextCursor = page && page.next_after === null ? null :
          (page ? parseRecoveryCursor(page.next_after) : null);
        if (!page || typeof page !== 'object' || Array.isArray(page) ||
            Object.keys(page).length !== 3 || page.schema_version !== 1 ||
            !Array.isArray(page.items) || page.items.length > 25 ||
            !(page.next_after === null || nextCursor !== null) ||
            (after !== null && previousCursor === null) ||
            !page.items.every(exactItem) ||
            new Set(page.items.map(item => item.application_id)).size !== page.items.length ||
            !page.items.every((item, index) => {
              const floor = index ? page.items[index - 1].application_id :
                (previousCursor === null ? null : previousCursor.applicationId);
              return floor === null || floor === undefined ||
                compareIdentifiers(item.application_id, floor) > 0;
            }) ||
            (page.next_after !== null &&
              ((previousCursor !== null &&
                compareIdentifiers(nextCursor.applicationId, previousCursor.applicationId) <= 0) ||
               (page.items.length > 0 &&
                compareIdentifiers(nextCursor.applicationId, page.items.at(-1).application_id) < 0)))) {
          throw new Error('Invalid employer-withdrawal recovery page.');
        }
        for (const item of page.items) {
          const row = document.createElement('li');
          row.textContent = item.application_id + ' — ' + item.application_status +
            ' — operation ' + item.operation_status + ' — version ' + item.state_version +
            ' — ' + item.updated_at;
          const button = document.createElement('button');
          button.type = 'button';
          button.textContent = 'Review application';
          button.setAttribute('aria-label', 'Review employer withdrawal for ' + item.application_id);
          button.addEventListener('click', () => {
            if (generation !== withdrawalRecoveryGeneration) return;
            guarded(async () => {
              await loadApplicationDetail(item.application_id, item.state_version, button);
              if (generation === withdrawalRecoveryGeneration) {
                byId('withdrawal-recovery-state').textContent =
                  'Application reloaded. Review its current version and provide a fresh explicit approval if still appropriate.';
              }
            }, true);
          });
          row.append(button);
          byId('withdrawal-recovery-items').append(row);
        }
        nextWithdrawalRecoveryCursor = page.next_after;
        byId('next-withdrawal-recoveries').disabled = nextWithdrawalRecoveryCursor === null;
        byId('withdrawal-recovery-state').textContent = pageSummary(
          page.items.length, 'withdrawal recovery', 'withdrawal recoveries',
          nextWithdrawalRecoveryCursor !== null,
          page.items.length ? 'Select an item to reload its application.' :
            (nextWithdrawalRecoveryCursor !== null ? 'Continue to scan older applications.' : ''));
      } catch (error) {
        if (generation === withdrawalRecoveryGeneration) {
          byId('withdrawal-recovery-items').replaceChildren();
          if (error.status === 409) {
            nextWithdrawalRecoveryCursor = null;
            byId('next-withdrawal-recoveries').disabled = true;
            byId('withdrawal-recovery-state').textContent =
              'The recovery list changed while paging. Reload pending employer withdrawals from the first page.';
          } else {
            nextWithdrawalRecoveryCursor = after;
            byId('next-withdrawal-recoveries').disabled = after === null;
            byId('withdrawal-recovery-state').textContent = after === null
              ? 'Load pending employer withdrawals to retry.'
              : 'Next recovery page failed. Retry Next withdrawal recovery page.';
          }
        }
        throw error;
      } finally {
        if (generation === withdrawalRecoveryGeneration) {
          byId('list-withdrawal-recoveries').disabled = false;
          byId('withdrawal-recovery-items').setAttribute('aria-busy', 'false');
        }
      }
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
    byId('list-withdrawal-recoveries').addEventListener(
      'click', () => guarded(() => loadWithdrawalRecoveries(), true));
    byId('next-withdrawal-recoveries').addEventListener('click', () => guarded(() => {
      if (nextWithdrawalRecoveryCursor !== null) return loadWithdrawalRecoveries(nextWithdrawalRecoveryCursor);
    }, true));
    byId('token').addEventListener('input', clearWithdrawalRecoveries);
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
      clearWithdrawalRecoveries();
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
      clearEvents(); clearApplications(); clearRunList(); clearWithdrawalRecoveries(); invalidateInputContext();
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
