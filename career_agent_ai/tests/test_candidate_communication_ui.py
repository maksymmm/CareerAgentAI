from __future__ import annotations

import sqlite3
from threading import Thread
from wsgiref.simple_server import WSGIRequestHandler, make_server

import pytest

from career_agent_ai.application.runtime.composition import RuntimeCandidateApp
from career_agent_ai.application.storage.sqlite_candidate_communication import SQLiteCandidateCommunicationStore
from career_agent_ai.application.storage.sqlite_communication_repository import SQLiteCommunicationRepository
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_sandbox_communication_provider import SQLiteSandboxCommunicationProvider


class QuietHandler(WSGIRequestHandler):
    def log_message(self, format, *args):
        pass


def test_candidate_dashboard_completes_sandbox_reply_approval_without_delivery(tmp_path):
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    database_path = tmp_path / "candidate.sqlite"
    database = SQLiteDatabase(str(database_path))
    SQLiteCommunicationRepository(database)
    SQLiteSandboxCommunicationProvider(database)
    SQLiteCandidateCommunicationStore(database)
    database.close()

    runtime = RuntimeCandidateApp(
        database_path=str(database_path),
        jobs=(),
        resolve_bearer=lambda token: {
            "candidate-token": "candidate-1",
            "other-token": "candidate-2",
        }.get(token),
    )
    server = make_server("127.0.0.1", 0, runtime, handler_class=QuietHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    reply_body = "Tuesday works for me. <script>window.__replyXss = true</script>"
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page()
            page_errors = []
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/sandbox/candidate")
            assert not page_errors, "; ".join(page_errors)
            page.locator("#token").fill("candidate-token")
            page.locator("#communication-message-id").fill("inbound-ui-1")
            page.locator("#communication-thread-id").fill("thread-ui-1")
            page.locator("#communication-sender").fill("recruiter@example.test")
            page.locator("#communication-subject").fill("Interview invitation")
            page.locator("#communication-body").fill(
                "Would Tuesday work? <img src=x onerror=window.__parentXss=true>"
            )
            page.locator("#import-message").click()
            page.locator("#communication-import-state").get_by_text(
                "Synthetic inbound message imported", exact=False
            ).wait_for()

            page.locator("#list-messages").click()
            page.locator("#owned-messages button").filter(
                has_text="Select inbound parent"
            ).click()
            page.locator("#selected-parent-state").get_by_text(
                "Selected inbound message", exact=False
            ).wait_for()
            page.locator("#reply-id").fill("reply-ui-1")
            page.locator("#reply-subject").fill("Re: Interview invitation")
            page.locator("#reply-body").fill(reply_body)
            page.locator("#create-reply-draft").click()
            page.locator("#reply-preview-state").get_by_text(
                "Draft preview ready", exact=False
            ).wait_for()
            assert "recruiter@example.test" in page.locator("#reply-parent-preview").text_content()
            assert reply_body in page.locator("#reply-body-preview").text_content()
            assert page.locator("#reply-parent-preview img").count() == 0
            assert page.locator("#reply-body-preview script").count() == 0
            assert page.evaluate("window.__replyXss") is None
            assert page.evaluate("window.__parentXss") is None
            assert page.locator("#approve-reply-preview").is_disabled()

            page.locator("#reply-approval-confirm").check()
            assert not page.locator("#approve-reply-preview").is_disabled()
            page.locator("#approve-reply-preview").click()
            page.locator("#reply-preview-state").get_by_text(
                "Approved. Approval only; no message has been sent", exact=False
            ).wait_for()
            assert page.locator("#approve-reply-preview").is_disabled()

            page.locator("#list-messages").click()
            page.locator("#owned-messages button").filter(
                has_text="Open saved reply preview"
            ).click()
            page.locator("#reply-preview-state").get_by_text(
                "Approved. Approval only; no message has been sent", exact=False
            ).wait_for()

            page.reload()
            page.locator("#token").fill("candidate-token")
            page.locator("#list-messages").click()
            page.locator("#owned-messages button").filter(
                has_text="Open saved reply preview"
            ).click()
            page.locator("#reply-preview-state").get_by_text(
                "Approved. Approval only; no message has been sent", exact=False
            ).wait_for()
            assert reply_body in page.locator("#reply-body-preview").text_content()
            assert page.locator("#reply-approval-confirm").is_disabled()
            assert page.locator("#approve-reply-preview").is_disabled()

            page.locator("#token").fill("other-token")
            assert page.locator("#owned-messages").text_content() == ""
            assert page.locator("#reply-parent-preview").text_content() == ""
            assert page.locator("#reply-body-preview").text_content() == ""
            assert page.locator("#approve-reply-preview").is_disabled()
            browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    connection = sqlite3.connect(database_path)
    try:
        counts = {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in (
                "sandbox_communication_intents",
                "sandbox_communication_attempts",
                "sandbox_communication_deliveries",
            )
        }
        directions = [row[0] for row in connection.execute(
            "SELECT direction FROM communication_messages ORDER BY message_id"
        ).fetchall()]
    finally:
        connection.close()
    assert counts == {
        "sandbox_communication_intents": 0,
        "sandbox_communication_attempts": 0,
        "sandbox_communication_deliveries": 0,
    }
    assert directions == ["inbound", "draft"]


def test_candidate_dashboard_executes_approved_reply_once_and_restores_delivery_after_reload(tmp_path):
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    database_path = tmp_path / "candidate.sqlite"
    database = SQLiteDatabase(str(database_path))
    SQLiteCommunicationRepository(database)
    SQLiteSandboxCommunicationProvider(database)
    SQLiteCandidateCommunicationStore(database)
    database.close()

    runtime = RuntimeCandidateApp(
        database_path=str(database_path),
        jobs=(),
        resolve_bearer=lambda token: {
            "candidate-token": "candidate-1",
            "other-token": "candidate-2",
        }.get(token),
    )
    server = make_server("127.0.0.1", 0, runtime, handler_class=QuietHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page()
            page_errors = []
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/sandbox/candidate")
            assert not page_errors, "; ".join(page_errors)
            page.locator("#token").fill("candidate-token")
            page.locator("#communication-message-id").fill("inbound-ui-send-1")
            page.locator("#communication-thread-id").fill("thread-ui-send-1")
            page.locator("#communication-sender").fill("recruiter@example.test")
            page.locator("#communication-subject").fill("Interview invitation")
            page.locator("#communication-body").fill("Would Tuesday work?")
            page.locator("#import-message").click()
            page.locator("#communication-import-state").get_by_text(
                "Synthetic inbound message imported", exact=False
            ).wait_for()

            page.locator("#list-messages").click()
            page.locator("#owned-messages button").filter(
                has_text="Select inbound parent"
            ).click()
            page.locator("#reply-id").fill("reply-ui-send-1")
            page.locator("#reply-subject").fill("Re: Interview invitation")
            page.locator("#reply-body").fill("Tuesday works for me.")
            page.locator("#create-reply-draft").click()
            page.locator("#reply-preview-state").get_by_text(
                "Draft preview ready", exact=False
            ).wait_for()
            page.locator("#reply-approval-confirm").check()
            page.locator("#approve-reply-preview").click()
            page.locator("#reply-preview-state").get_by_text(
                "Approved. Approval only; no message has been sent", exact=False
            ).wait_for()

            page.locator("#reply-send-confirm").check()
            assert not page.locator("#execute-reply").is_disabled()
            page.locator("#execute-reply").click()
            page.locator("#reply-execution-state").get_by_text(
                "Delivered in the no-network sandbox", exact=False
            ).wait_for()
            assert '"direction": "outbound"' in page.locator("#reply-body-preview").text_content()
            assert page.locator("#execute-reply").is_disabled()
            assert page.locator("#reply-send-confirm").is_disabled()

            page.locator("#refresh-reply-execution").click()
            page.locator("#reply-execution-state").get_by_text(
                "Delivered in the no-network sandbox", exact=False
            ).wait_for()
            page.reload()
            page.locator("#token").fill("candidate-token")
            page.locator("#load-reply-id").fill("reply-ui-send-1")
            page.locator("#load-reply-preview").click()
            page.locator("#reply-execution-state").get_by_text(
                "Delivered in the no-network sandbox", exact=False
            ).wait_for()
            assert '"direction": "outbound"' in page.locator("#reply-body-preview").text_content()
            assert page.locator("#execute-reply").is_disabled()

            page.locator("#token").fill("other-token")
            assert page.locator("#reply-parent-preview").text_content() == ""
            assert page.locator("#reply-body-preview").text_content() == ""
            assert page.locator("#reply-execution-panel").is_hidden()
            browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    connection = sqlite3.connect(database_path)
    try:
        intents = connection.execute(
            "SELECT COUNT(*) FROM sandbox_communication_intents"
        ).fetchone()[0]
        attempts = connection.execute(
            "SELECT COUNT(*) FROM sandbox_communication_attempts"
        ).fetchone()[0]
        deliveries = connection.execute(
            "SELECT COUNT(*) FROM sandbox_communication_deliveries"
        ).fetchone()[0]
        replays = connection.execute(
            "SELECT COALESCE(SUM(replays), 0) FROM sandbox_communication_deliveries"
        ).fetchone()[0]
        directions = [
            row[0] for row in connection.execute(
                "SELECT direction FROM communication_messages ORDER BY message_id"
            ).fetchall()
        ]
    finally:
        connection.close()
    assert (intents, attempts, deliveries, replays) == (1, 1, 1, 0)
    assert directions == ["inbound", "outbound"]
