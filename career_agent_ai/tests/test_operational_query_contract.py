from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from career_agent_ai.application.api.operational_api import (
    OperationalApiService,
    OperationalWSGIApp,
)


class EmptyProbe:
    def inspect(self, *, now, stale_after_seconds):
        return ()


def _request(query: str, *, token: str = "operational-test-token-" + "x" * 24):
    app = OperationalWSGIApp(
        OperationalApiService(
            EmptyProbe(),
            clock=lambda: datetime(2026, 12, 19, tzinfo=timezone.utc),
            identity_key=b"i" * 32,
        ),
        bearer_token=token,
    )
    captured = {}

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = dict(headers)

    body = b"".join(
        app(
            {
                "REQUEST_METHOD": "GET",
                "PATH_INFO": "/v1/operational/issues",
                "QUERY_STRING": query,
                "HTTP_AUTHORIZATION": "Bearer " + token,
            },
            start_response,
        )
    )
    return captured, json.loads(body)


@pytest.mark.parametrize(
    "query",
    [
        "unexpected=true",
        "limit=10&unexpected=true",
        "limit=10&limit=20",
        "limit",
        "limit=%ZZ",
        "limit=%FF",
        "limit=10&stale_after_seconds=20&extra=1",
        "limit=10&stale_after_seconds=20&",
    ],
)
def test_operational_issue_query_rejects_unknown_or_malformed_parameters(query):
    response, payload = _request(query)
    assert response["status"] == "400 Bad Request"
    assert payload["error"] == "invalid_request"


@pytest.mark.parametrize(
    ("query", "expected_limit", "expected_stale"),
    [
        ("", 100, 3600),
        ("limit=1", 1, 3600),
        ("stale_after_seconds=604800&limit=500", 500, 604800),
    ],
)
def test_operational_issue_query_accepts_only_documented_bounded_parameters(
    query, expected_limit, expected_stale
):
    class RecordingProbe:
        def __init__(self):
            self.arguments = None

        def inspect_page(self, *, now, stale_after_seconds, limit):
            from career_agent_ai.application.observability import OperationalIssuePage

            self.arguments = (stale_after_seconds, limit)
            return OperationalIssuePage(issues=(), truncated=False)

    probe = RecordingProbe()
    token = "operational-test-token-" + "x" * 24
    app = OperationalWSGIApp(
        OperationalApiService(
            probe,
            clock=lambda: datetime(2026, 12, 19, tzinfo=timezone.utc),
            identity_key=b"i" * 32,
        ),
        bearer_token=token,
    )
    captured = {}

    def start_response(status, headers):
        captured["status"] = status

    body = b"".join(
        app(
            {
                "REQUEST_METHOD": "GET",
                "PATH_INFO": "/v1/operational/issues",
                "QUERY_STRING": query,
                "HTTP_AUTHORIZATION": "Bearer " + token,
            },
            start_response,
        )
    )
    assert captured["status"] == "200 OK"
    assert json.loads(body)["issues"] == []
    assert probe.arguments == (expected_stale, expected_limit)
