"""Strict WSGI method handling for the read-only operational API."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Any

import pytest

from career_agent_ai.application.api.operational_api import (
    OperationalApiService,
    OperationalWSGIApp,
)


TOKEN = "operational-test-token-" + ("x" * 24)
NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)


class _Probe:
    def __init__(self) -> None:
        self.calls = 0

    def inspect(self, *, now: datetime, stale_after_seconds: int) -> tuple[object, ...]:
        self.calls += 1
        return ()


def _call(
    app: OperationalWSGIApp,
    environ: dict[str, Any],
) -> tuple[str, dict[str, str], dict[str, Any]]:
    captured: list[tuple[str, list[tuple[str, str]]]] = []

    def start_response(status: str, headers: list[tuple[str, str]]) -> None:
        captured.append((status, headers))

    body = b"".join(app(environ, start_response))
    status, headers = captured[0]
    return status, dict(headers), json.loads(body)


@pytest.mark.parametrize(
    "path",
    ["/healthz", "/v1/operational/issues"],
)
@pytest.mark.parametrize(
    "method,include_method",
    [
        pytest.param(None, False, id="missing"),
        pytest.param("", True, id="empty"),
        pytest.param("get", True, id="lowercase"),
        pytest.param("GET\n", True, id="control-character"),
        pytest.param("GÉT", True, id="non-ascii"),
        pytest.param(1, True, id="integer"),
        pytest.param(True, True, id="boolean"),
        pytest.param("POST", True, id="unsupported"),
    ],
)
def test_operational_wsgi_rejects_noncanonical_methods_before_auth_or_probe(
    path: str,
    method: object,
    include_method: bool,
) -> None:
    probe = _Probe()
    app = OperationalWSGIApp(
        OperationalApiService(probe, clock=lambda: NOW),
        bearer_token=TOKEN,
    )
    environ: dict[str, Any] = {
        "PATH_INFO": path,
        "QUERY_STRING": "",
        "HTTP_AUTHORIZATION": "Bearer " + TOKEN,
    }
    if include_method:
        environ["REQUEST_METHOD"] = method

    status, headers, payload = _call(app, environ)

    assert status == "405 Method Not Allowed"
    assert headers["Allow"] == "GET"
    assert payload == {"error": "method_not_allowed"}
    assert probe.calls == 0


def test_operational_wsgi_accepts_exact_get_for_authenticated_issues() -> None:
    probe = _Probe()
    app = OperationalWSGIApp(
        OperationalApiService(probe, clock=lambda: NOW),
        bearer_token=TOKEN,
    )

    status, _, payload = _call(
        app,
        {
            "REQUEST_METHOD": "GET",
            "PATH_INFO": "/v1/operational/issues",
            "QUERY_STRING": "",
            "HTTP_AUTHORIZATION": "Bearer " + TOKEN,
        },
    )

    assert status == "200 OK"
    assert payload["generated_at"] == NOW.isoformat()
    assert payload["issues"] == []
    assert probe.calls == 1


def test_operational_wsgi_keeps_exact_get_health_independent_of_storage() -> None:
    probe = _Probe()
    app = OperationalWSGIApp(
        OperationalApiService(probe, clock=lambda: NOW),
        bearer_token=TOKEN,
    )

    status, _, payload = _call(
        app,
        {
            "REQUEST_METHOD": "GET",
            "PATH_INFO": "/healthz",
            "QUERY_STRING": "",
        },
    )

    assert status == "200 OK"
    assert payload == {"status": "ok"}
    assert probe.calls == 0
