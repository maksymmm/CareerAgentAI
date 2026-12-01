"""Independent-runtime idempotency acceptance for candidate employer withdrawal."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from wsgiref.simple_server import WSGIRequestHandler, make_server

from career_agent_ai.application.external_actions import ExternalActionStatus
from career_agent_ai.application.jobs.candidate_employer_application_withdrawal_service import (
    CandidateEmployerApplicationWithdrawalService,
)
from career_agent_ai.application.jobs.job_application_status import JobApplicationStatus
from career_agent_ai.application.runtime.composition import RuntimeCandidateApp
from career_agent_ai.application.storage.sqlite_sandbox_withdrawal_provider import (
    SandboxApplicationWithdrawalOutcome,
)
from career_agent_ai.tests.test_candidate_employer_withdrawal_workflow import (
    APPLICATION_ID,
    USER_ID,
    _body,
    _inspect,
    _seed_application,
)


class QuietHandler(WSGIRequestHandler):
    """Suppress request logs from the loopback-only integration servers."""

    def log_message(self, format, *args):
        pass


def _serve(runtime: RuntimeCandidateApp):
    """Start one independent candidate runtime behind a loopback WSGI listener."""
    server = make_server(
        "127.0.0.1", 0, runtime, handler_class=QuietHandler
    )
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = (
        f"http://127.0.0.1:{server.server_port}"
        "/v1/candidate/application/withdraw-employer"
    )
    return server, thread, url


def _stop(server, thread) -> None:
    """Stop one loopback listener and wait for its serving thread to exit."""
    server.shutdown()
    thread.join(timeout=10)
    assert not thread.is_alive()
    server.server_close()


def _post(url: str, *, state_version: int = 2):
    """Submit one explicit candidate withdrawal approval over authenticated HTTP."""
    payload = json.dumps(
        _body(state_version=state_version), separators=(",", ":")
    ).encode("utf-8")
    request = Request(
        url,
        data=payload,
        headers={
            "Authorization": "Bearer valid",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=15) as response:
            return response.status, json.loads(response.read())
    except HTTPError as error:
        return error.code, json.loads(error.read())


def test_candidate_employer_withdrawal_is_single_winner_across_independent_runtimes(
    tmp_path,
):
    """Two request-local runtimes share one durable withdrawal effect and terminal result."""
    path = tmp_path / "candidate-withdrawal-independent-runtimes.sqlite"
    _seed_application(path)
    operation_id = CandidateEmployerApplicationWithdrawalService.operation_id_for(
        USER_ID, APPLICATION_ID
    )

    provider_entered = Event()
    release_provider = Event()
    second_authenticated = Event()
    first_plan_calls = []
    second_plan_calls = []

    def hold_first_attempt(received_operation_id, attempt_no):
        first_plan_calls.append((received_operation_id, attempt_no))
        provider_entered.set()
        if not release_provider.wait(timeout=15):
            raise TimeoutError("The test did not release the first withdrawal attempt.")
        return SandboxApplicationWithdrawalOutcome.SUCCESS

    def reject_second_attempt(received_operation_id, attempt_no):
        second_plan_calls.append((received_operation_id, attempt_no))
        raise AssertionError("A duplicate runtime must not execute another provider plan.")

    def resolve_second_bearer(token):
        if token != "valid":
            return None
        second_authenticated.set()
        return USER_ID

    first = RuntimeCandidateApp(
        database_path=str(path),
        jobs=(),
        resolve_bearer=lambda token: USER_ID if token == "valid" else None,
        withdrawal_outcome_plan=hold_first_attempt,
    )
    second = RuntimeCandidateApp(
        database_path=str(path),
        jobs=(),
        resolve_bearer=resolve_second_bearer,
        withdrawal_outcome_plan=reject_second_attempt,
    )

    first_server = first_thread = second_server = second_thread = None
    try:
        first_server, first_thread, first_url = _serve(first)
        second_server, second_thread, second_url = _serve(second)

        with ThreadPoolExecutor(max_workers=2) as executor:
            first_future = executor.submit(_post, first_url)
            assert provider_entered.wait(timeout=10)

            second_future = executor.submit(_post, second_url)
            assert second_authenticated.wait(timeout=10)

            # The second request has reached its independent authenticated runtime
            # while the first provider callback is still held inside the sandbox.
            release_provider.set()
            first_result = first_future.result(timeout=20)
            second_result = second_future.result(timeout=20)

        results = (first_result, second_result)
        assert all(status in {200, 409} for status, _ in results)
        assert any(status == 200 for status, _ in results)
        for status, body in results:
            if status == 409:
                assert body == {"error": "approval_conflict"}

        successful_bodies = [
            body for status, body in results if status == 200
        ]
        assert all(body == successful_bodies[0] for body in successful_bodies)

        # A terminal replay through the other runtime is read-only and returns
        # the same candidate-safe result without invoking either outcome plan.
        replay_status, replay_body = _post(second_url, state_version=3)
        assert replay_status == 200
        assert replay_body == successful_bodies[0]
        assert replay_body["status"] == "withdrawn"
        assert replay_body["state_version"] == 3
        assert replay_body["provider_status"] == "confirmed"

        assert first_plan_calls == [(operation_id, 1)]
        assert second_plan_calls == []

        attempts, effects, operation, application = _inspect(path, operation_id)
        assert attempts == (SandboxApplicationWithdrawalOutcome.SUCCESS,)
        assert len(effects) == 1
        assert effects[0].replays == 0
        assert operation.status is ExternalActionStatus.SUCCEEDED
        assert application.status is JobApplicationStatus.WITHDRAWN
    finally:
        release_provider.set()
        if second_server is not None:
            _stop(second_server, second_thread)
        if first_server is not None:
            _stop(first_server, first_thread)
        first.close()
        second.close()
