from __future__ import annotations

import pytest

from career_agent_ai.application.api.operational_api import (
    OperationalApiService,
    OperationalWSGIApp,
)
from career_agent_ai.application.api.operational_recovery_ui import (
    operator_recovery_css,
    operator_recovery_html,
    operator_recovery_js,
)
from career_agent_ai.application.storage.sqlite_database import SQLiteDatabase
from career_agent_ai.application.storage.sqlite_operational_probe import SQLiteOperationalProbe


def _call(app, *, method: str | None = "GET", path: str = "/operator/recovery"):
    captured = {}

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = dict(headers)

    body = b"".join(
        app(
            {
                **({} if method is None else {"REQUEST_METHOD": method}),
                "PATH_INFO": path,
                "QUERY_STRING": "",
                "HTTP_AUTHORIZATION": "",
            },
            start_response,
        )
    )
    return captured, body


def test_operator_recovery_assets_are_external_and_client_is_strict_read_only():
    page = operator_recovery_html().decode("utf-8")
    script = operator_recovery_js().decode("utf-8")
    style = operator_recovery_css().decode("utf-8")
    assert "<title>CareerAgentAI operational recovery</title>" in page
    assert 'href="/operator/recovery.css"' in page
    assert 'src="/operator/recovery.js"' in page
    assert "<style>" not in page and "<script>" not in page
    assert "localStorage" not in script and "sessionStorage" not in script
    assert "innerHTML" not in script
    assert "method:'GET'" in script
    assert "credentials:'omit'" in script
    assert "does not approve, reconcile, retry, or execute provider actions" in page
    assert "entity_id" in script and "error_present" in script
    assert "new TextDecoder('utf-8',{fatal:true})" in script
    assert "Object.hasOwn(d,'age_seconds')" in script
    assert "grid" in style


def test_operator_timestamp_validation_checks_gregorian_calendar_and_offset_ranges():
    script = operator_recovery_js().decode("utf-8")
    assert "const match=value.match(" in script
    assert "const leap=year%4===0&&(year%100!==0||year%400===0);" in script
    assert "daysInMonth=[31,leap?29:28" in script
    assert "day<=daysInMonth[month-1]" in script
    assert "hour<=23&&minute<=59&&second<=59" in script
    assert "offsetHour<=23&&offsetMinute<=59" in script


def test_operational_wsgi_serves_recovery_assets_with_strict_security_headers():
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
        assert "script-src 'self'" in csp
        assert "style-src 'self'" in csp
        assert "connect-src 'self'" in csp
        assert "unsafe-inline" not in csp
        assert b"Operational bearer token" in body
        assert b"operational-ui-token-" not in body

        script, js_body = _call(app, path="/operator/recovery.js")
        style, css_body = _call(app, path="/operator/recovery.css")
        assert script["status"] == style["status"] == "200 OK"
        assert script["headers"]["Content-Type"] == "text/javascript; charset=utf-8"
        assert style["headers"]["Content-Type"] == "text/css; charset=utf-8"
        assert b"localStorage" not in js_body and b"innerHTML" not in js_body
        assert b"font:" in css_body
    finally:
        database.close()


@pytest.mark.parametrize("method", [None, "", "get", "POST", "DELETE"])
def test_operator_recovery_assets_reject_missing_and_noncanonical_methods(method):
    database = SQLiteDatabase()
    try:
        app = OperationalWSGIApp(
            OperationalApiService(SQLiteOperationalProbe(database)),
            bearer_token="operational-ui-token-" + ("x" * 24),
        )
        for path in ("/operator/recovery", "/operator/recovery.js", "/operator/recovery.css"):
            meta, body = _call(app, method=method, path=path)
            assert meta["status"] == "405 Method Not Allowed"
            assert meta["headers"]["Allow"] == "GET"
            assert b"method_not_allowed" in body
        unauthorized, _ = _call(app, path="/v1/operational/issues")
        assert unauthorized["status"] == "401 Unauthorized"
    finally:
        database.close()
