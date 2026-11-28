"""Chromium proof for timeout-after-effect decline recovery after a fresh browser restart."""

from __future__ import annotations

import sqlite3
from threading import Thread
from wsgiref.simple_server import WSGIRequestHandler, make_server

import pytest

from career_agent_ai.application.api.candidate_schedule_decisions import (
    CandidateScheduleDeclineWSGIApp,
)
from career_agent_ai.application.runtime.composition import RuntimeCandidateApp
from career_agent_ai.application.storage.sqlite_sandbox_calendar_provider import (
    SandboxCalendarOutcome,
)
from career_agent_ai.tests.test_candidate_schedule_decisions import (
    EVENT_ID,
    OWNER,
    _event,
    _seed,
)


class QuietHandler(WSGIRequestHandler):
    """Suppress request logs from the loopback-only browser test servers."""

    def log_message(self, format, *args):
        pass


def _serve(runtime):
    """Start one candidate runtime behind an authenticated loopback listener."""
    server = make_server("127.0.0.1", 0, runtime, handler_class=QuietHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, f"http://127.0.0.1:{server.server_port}"


def _stop(server, thread):
    """Stop one loopback listener and wait for its serving thread to exit."""
    server.shutdown()
    thread.join(timeout=10)
    assert not thread.is_alive()
    server.server_close()


def _open_event_in_browser(page, base_url, expect):
    """Load an owned event and its durable pending-decline projection."""
    page.goto(base_url + "/sandbox/candidate")
    page.locator("#token").fill("owner-token")
    page.locator("#list-events").click()
    expect(page.locator("#owned-events")).to_contain_text("Sandbox GmbH")
    page.locator("#owned-events button").click()
    expect(page.locator("#event-detail")).to_contain_text(EVENT_ID)


def _durable_snapshot(path):
    """Read the exact event, operation, provider attempt, and effect rows."""
    operation_id = CandidateScheduleDeclineWSGIApp._operation_id(OWNER, EVENT_ID, 1)
    connection = sqlite3.connect(path)
    try:
        event = connection.execute(
            """
            SELECT status, version, active_action_operation_id
            FROM scheduling_events
            WHERE event_id = ? AND candidate_id = ?
            """,
            (EVENT_ID, OWNER),
        ).fetchone()
        operation = connection.execute(
            """
            SELECT action_type, status
            FROM external_action_operations
            WHERE operation_id = ?
            """,
            (operation_id,),
        ).fetchone()
        attempts = connection.execute(
            """
            SELECT attempt_no, outcome
            FROM sandbox_calendar_attempts
            WHERE operation_id = ?
            ORDER BY attempt_no
            """,
            (operation_id,),
        ).fetchall()
        effect = connection.execute(
            """
            SELECT action, replays
            FROM sandbox_calendar_effects
            WHERE operation_id = ?
            """,
            (operation_id,),
        ).fetchone()
        return event, operation, attempts, effect
    finally:
        connection.close()


def test_browser_restart_discards_stale_decline_attestation_and_reconciles_timeout(
    tmp_path,
):
    """A fresh browser must re-attest before evidence-only recovery, without replay."""
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    from playwright.sync_api import expect

    path = tmp_path / "candidate-decline-browser-timeout-restart.sqlite"
    _seed(path, _event())
    operation_id = CandidateScheduleDeclineWSGIApp._operation_id(OWNER, EVENT_ID, 1)
    resolve_bearer = lambda token: {
        "owner-token": OWNER,
        "foreign-token": "candidate-2",
    }.get(token)

    first_plan_calls = []

    def timeout_after_effect(operation_id, attempt_no):
        first_plan_calls.append((operation_id, attempt_no))
        return SandboxCalendarOutcome.TIMEOUT_AFTER_EFFECT

    first_runtime = RuntimeCandidateApp(
        database_path=str(path),
        jobs=(),
        resolve_bearer=resolve_bearer,
        calendar_outcome_plan=timeout_after_effect,
    )
    second_plan_calls = []

    def reject_second_provider_attempt(operation_id, attempt_no):
        second_plan_calls.append((operation_id, attempt_no))
        raise AssertionError(
            "Browser recovery must use provider evidence, never a second calendar attempt."
        )

    second_runtime = None
    first_server = first_thread = second_server = second_thread = None
    first_browser = second_browser = None

    with sync_playwright() as playwright:
        try:
            first_browser = playwright.chromium.launch(headless=True)
            first_server, first_thread, first_url = _serve(first_runtime)
            first_page = first_browser.new_page()
            _open_event_in_browser(first_page, first_url, expect)

            expect(first_page.locator("#decline-confirmed")).to_be_enabled()
            first_page.locator("#decline-confirmed").check()
            first_page.locator("#decline-event").click()
            expect(
                first_page.locator("#decline-reconciliation-state")
            ).to_contain_text("Provider outcome is uncertain.")
            expect(
                first_page.locator("#decline-reconciliation-verified")
            ).to_be_enabled()

            # Simulate an attestation in the old browser session. It must not be
            # carried into the new browser even though the durable intent survives.
            first_page.locator("#decline-reconciliation-verified").check()
            expect(
                first_page.locator("#confirm-decline-completed")
            ).to_be_enabled()
            expect(
                first_page.locator("#confirm-decline-no-effect")
            ).to_be_enabled()

            after_timeout = _durable_snapshot(str(path))
            # A timeout occurs before the scheduling transition is committed:
            # the provider effect is durable, while the source event and active
            # operation pointer remain available for evidence reconciliation.
            assert after_timeout[0] == ("proposed", 1, operation_id)
            assert after_timeout[1] == ("calendar.decline", "reconciliation_required")
            assert after_timeout[2] == [(1, "timeout_after_effect")]
            assert after_timeout[3] == ("decline", 0)
            assert len(first_plan_calls) == 1

            first_page.close()
            _stop(first_server, first_thread)
            first_server = first_thread = None
            first_runtime.close()
            first_browser.close()
            first_browser = None

            second_runtime = RuntimeCandidateApp(
                database_path=str(path),
                jobs=(),
                resolve_bearer=resolve_bearer,
                calendar_outcome_plan=reject_second_provider_attempt,
            )
            second_server, second_thread, second_url = _serve(second_runtime)
            second_browser = playwright.chromium.launch(headless=True)
            second_page = second_browser.new_page()
            _open_event_in_browser(second_page, second_url, expect)

            expect(
                second_page.locator("#decline-reconciliation-state")
            ).to_contain_text(
                "An ambiguous interview decline was restored from durable storage."
            )
            expect(
                second_page.locator("#decline-reconciliation-verified")
            ).not_to_be_checked()
            expect(
                second_page.locator("#confirm-decline-completed")
            ).to_be_disabled()
            expect(
                second_page.locator("#confirm-decline-no-effect")
            ).to_be_disabled()

            # Event detail and pending lookup are read-only after restart.
            assert _durable_snapshot(str(path)) == after_timeout
            assert second_plan_calls == []

            # Only a new explicit attestation in the fresh browser enables the
            # provider-evidence reconciliation endpoint.
            second_page.locator("#decline-reconciliation-verified").check()
            expect(
                second_page.locator("#confirm-decline-completed")
            ).to_be_enabled()
            second_page.locator("#confirm-decline-completed").click()
            expect(
                second_page.locator("#decline-reconciliation-state")
            ).to_contain_text("Provider evidence confirmed the interview decline.")
            expect(second_page.locator("#event-detail")).to_contain_text(
                '"status": "declined"'
            )
            expect(second_page.locator("#event-detail")).to_contain_text(
                '"state_version": 2'
            )

            final_snapshot = _durable_snapshot(str(path))
            assert final_snapshot[0] == ("declined", 2, None)
            assert final_snapshot[1] == ("calendar.decline", "succeeded")
            assert final_snapshot[2] == [(1, "timeout_after_effect")]
            assert final_snapshot[3] == ("decline", 0)
            assert len(first_plan_calls) == 1
            assert second_plan_calls == []
        finally:
            if first_server is not None:
                _stop(first_server, first_thread)
            if second_server is not None:
                _stop(second_server, second_thread)
            first_runtime.close()
            if second_runtime is not None:
                second_runtime.close()
            if first_browser is not None:
                first_browser.close()
            if second_browser is not None:
                second_browser.close()
