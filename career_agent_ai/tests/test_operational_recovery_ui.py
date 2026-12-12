from __future__ import annotations

from career_agent_ai.application.api.operational_api import (
    OperationalApiService,
    OperationalWSGIApp,
)
from career_agent_ai.application.api.operational_recovery_ui import operator_recovery_html
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_operational_probe import SQLiteOperationalProbe


def _call(app, *, method: str = "GET", path: str = "/operator/recovery"):
    captured = {}

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = dict(headers)

    body = b"".join(
        app(
            {
                "REQUEST_METHOD": method,
                "PATH_INFO": path,
                "QUERY_STRING": "",
                "HTTP_AUTHORIZATION": "",
            },
            start_response,
        )
    )
    return captured, body


def test_operator_recovery_page_is_static_credential_free_and_read_only():
    page = operator_recovery_html().decode("utf-8")
    assert "<title>CareerAgentAI operational recovery</title>" in page
    assert "/v1/operational/issues" in page
    assert "localStorage" not in page
    assert "sessionStorage" not in page
    assert "innerHTML" not in page
    assert "method:'GET'" in page
    assert "credentials:'omit'" in page
    assert "does not approve, reconcile, retry, or execute provider actions" in page
    assert "entity_id" in page
    assert "error_present" in page
    assert "new TextDecoder('utf-8',{fatal:true})" in page


def test_operational_wsgi_serves_recovery_shell_with_security_headers():
    database = SQLiteDatabase()
    try:
        app = OperationalWSGIApp(
            OperationalApiService(SQLiteOperationalProbe(database)),
            bearer_token="operational-ui-token-" + ("x" * 24),
        )
        meta, body = _call(app)
        assert meta["status"] == "200 OK"
        assert meta["headers"]["Content-Type"] == "text/html; charset=utf-8"
        assert meta["headers"]["Cache-Control"] == "no-store"
        assert meta["headers"]["Pragma"] == "no-cache"
        assert meta["headers"]["X-Content-Type-Options"] == "nosniff"
        assert meta["headers"]["X-Frame-Options"] == "DENY"
        assert meta["headers"]["Referrer-Policy"] == "no-referrer"
        csp = meta["headers"]["Content-Security-Policy"]
        assert "default-src 'none'" in csp
        assert "connect-src 'self'" in csp
        assert b"Operational bearer token" in body
        assert b"operational-ui-token-" not in body
    finally:
        database.close()


def test_operator_recovery_shell_is_only_get_and_not_an_api_auth_bypass():
    database = SQLiteDatabase()
    try:
        app = OperationalWSGIApp(
            OperationalApiService(SQLiteOperationalProbe(database)),
            bearer_token="operational-ui-token-" + ("x" * 24),
        )
        meta, body = _call(app, method="POST")
        assert meta["status"] == "405 Method Not Allowed"
        assert meta["headers"]["Allow"] == "GET"
        assert b'method_not_allowed' in body
        unauthorized, _ = _call(app, path="/v1/operational/issues")
        assert unauthorized["status"] == "401 Unauthorized"
    finally:
        database.close()
