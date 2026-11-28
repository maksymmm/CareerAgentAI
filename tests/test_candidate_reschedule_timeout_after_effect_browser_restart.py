"""Browser/runtime restart regression for a provider timeout after reschedule effect."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from threading import Thread
from wsgiref.simple_server import WSGIRequestHandler, make_server

import pytest

from career_agent_ai.application.api.candidate_schedule_actions import (
    CandidateScheduleActionWSGIApp,
)
from career_agent_ai.application.storage.sqlite_sandbox_calendar_provider import (
    SandboxCalendarOutcome,
)
from career_agent_ai.tests.test_candidate_schedule_actions import (
    Candidate,
    END,
    EVENT_ID,
    OWNER,
    PENDING_END,
    PENDING_START,
    START,
    ZONE,
    _event,
    _seed,
)


class QuietHandler(WSGIRequestHandler):
    """Suppress request logs from the loopback-only test server."""

    def log_message(self, format, *args):
        pass


def _serve(candidate):
    """Start one independent candidate runtime behind loopback WSGI."""
    server = make_server(
        "127.0.0.1", 0, candidate.app, handler_class=QuietHandler
    )
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def _stop(server, thread):
    """Stop one runtime and wait for its listener thread to exit."""
    server.shutdown()
    thread.join(timeout=10)
    assert not thread.is_alive()
    server.server_close()


def _snapshot(path, operation_id):
    """Read the event, operation, provider attempt, and effect from durable SQLite."""
    connection = sqlite3.connect(path)
    try:
        event = connection.execute(
            "SELECT status, version, active_action_operation_id "
            "FROM scheduling_events WHERE event_id = ?",
            (EVENT_ID,),
        ).fetchone()
        operation = connection.execute(
            "SELECT status FROM external_action_operations WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
        attempts = connection.execute(
            "SELECT attempt_no, outcome FROM sandbox_calendar_attempts "
            "WHERE operation_id = ? ORDER BY attempt_no",
            (operation_id,),
        ).fetchall()
        effect = connection.execute(
            "SELECT action, replays FROM sandbox_calendar_effects "
            "WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
        return {
            "event": event,
            "operation": operation,
            "attempts": attempts,
            "effect": effect,
        }
    finally:
        connection.close()


def test_candidate_browser_recovers_reschedule_timeout_after_effect_across_runtime_restart(
    tmp_path,
):
    """A fresh browser/runtime reconciles durable evidence without a second calendar effect."""
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    from playwright.sync_api import expect

    path = tmp_path / "candidate-reschedule-timeout-after-effect.sqlite"
    _seed(path, _event())

    first_plan_calls = []

    def timeout_after_effect(operation_id, attempt_no):
        first_plan_calls.append((operation_id, attempt_no))
        return SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT

    first = Candidate(path, timeout_after_effect)
    first_server = first_thread = None
    second = None
    second_server = second_thread = None
    second_plan_calls = []

    def unexpected_second_attempt(operation_id, attempt_no):
        second_plan_calls.append((operation_id, attempt_no))
        raise AssertionError("Recovery must not invoke the provider outcome plan.")

    target_start = datetime.fromisoformat(START).astimezone(timezone.utc)
    target_end = datetime.fromisoformat(END).astimezone(timezone.utc)
    operation_id = CandidateScheduleActionWSGIApp._operation_id(
        OWNER, EVENT_ID, 1, target_start, target_end, ZONE
    )

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            first_server, first_thread = _serve(first)
            first_page = browser.new_page()
            first_page.goto(
                f"http://127.0.0.1:{first_server.server_port}/sandbox/candidate"
            )
            first_page.locator("#token").fill("owner-token")
            first_page.locator("#list-events").click()
            first_page.get_by_role(
                "button", name=f"View event 1: {EVENT_ID}"
            ).wait_for()
            first_page.get_by_role(
                "button", name=f"View event 1: {EVENT_ID}"
            ).click()
            first_page.locator("#event-detail").get_by_text(
                '"state_version": 1'
            ).wait_for()

            first_page.locator("#reschedule-start").fill(START)
            first_page.locator("#reschedule-end").fill(END)
            first_page.locator("#reschedule-timezone").fill(ZONE)
            first_page.locator("#request-reschedule").click()
            expect(
                first_page.locator("#reschedule-reconciliation-state")
            ).to_contain_text("Provider outcome is uncertain")

            after_timeout = _snapshot(path, operation_id)
            assert after_timeout["event"] == (
                "accepted", 1, operation_id
            )
            assert after_timeout["operation"] == ("reconciliation_required",)
            assert after_timeout["attempts"] == [
                (1, SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT.value)
            ]
            assert after_timeout["effect"] == ("reschedule", 0)
            assert first_plan_calls == [(operation_id, 1)]

            assert first_page.locator("#reschedule-start").is_disabled()
            assert first_page.locator("#request-reschedule").is_disabled()
            assert first_page.locator("#confirm-reschedule-completed").is_disabled()
            assert first_page.locator("#confirm-reschedule-no-effect").is_disabled()
            assert not first_page.locator(
                "#reschedule-reconciliation-verified"
            ).is_disabled()

            first_page.close()
            _stop(first_server, first_thread)
            first_server = first_thread = None
            first.close()
            first = None

            # The second runtime has an outcome plan that fails if any provider
            # attempt is made. Evidence lookup and reconciliation must be read-only
            # with respect to provider execution.
            second = Candidate(path, unexpected_second_attempt)
            second_server, second_thread = _serve(second)
            page = browser.new_page()
            page.goto(
                f"http://127.0.0.1:{second_server.server_port}/sandbox/candidate"
            )
            page.locator("#token").fill("owner-token")
            page.locator("#list-pending-reschedules").click()

            review = page.get_by_role(
                "button",
                name=f"Review pending reschedule for event {EVENT_ID}",
            )
            review.wait_for()
            assert page.locator("#pending-reschedule-items").get_by_role(
                "button"
            ).count() == 1
            review.click()

            expect(
                page.locator("#reschedule-reconciliation-state")
            ).to_contain_text(
                "An ambiguous reschedule was restored from durable storage"
            )
            assert page.locator("#reschedule-start").input_value() == PENDING_START
            assert page.locator("#reschedule-end").input_value() == PENDING_END
            assert page.locator("#reschedule-timezone").input_value() == ZONE
            assert not page.locator(
                "#reschedule-reconciliation-verified"
            ).is_checked()
            assert page.locator(
                "#confirm-reschedule-completed"
            ).is_disabled()
            assert page.locator(
                "#confirm-reschedule-no-effect"
            ).is_disabled()

            # Discovery and authoritative pending restoration must not mutate
            # the event, operation, attempt ledger, or provider effect.
            assert _snapshot(path, operation_id) == after_timeout
            assert second_plan_calls == []

            page.locator("#reschedule-reconciliation-verified").check()
            page.locator("#confirm-reschedule-completed").click()
            expect(page.locator("#reschedule-state")).to_contain_text(
                "Provider evidence confirmed the sandbox reschedule"
            )
            expect(page.locator("#event-detail")).to_contain_text(
                '"status": "reschedule_requested"'
            )
            expect(page.locator("#event-detail")).to_contain_text(
                '"state_version": 2'
            )
            assert page.locator(
                "#confirm-reschedule-completed"
            ).is_disabled()
            assert page.locator(
                "#confirm-reschedule-no-effect"
            ).is_disabled()

            assert _snapshot(path, operation_id) == {
                "event": ("reschedule_requested", 2, None),
                "operation": ("succeeded",),
                "attempts": [
                    (1, SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT.value)
                ],
                "effect": ("reschedule", 0),
            }
            assert first_plan_calls == [(operation_id, 1)]
            assert second_plan_calls == []
        finally:
            if first_server is not None:
                _stop(first_server, first_thread)
            if second_server is not None:
                _stop(second_server, second_thread)
            if first is not None:
                first.close()
            if second is not None:
                second.close()
            browser.close()
