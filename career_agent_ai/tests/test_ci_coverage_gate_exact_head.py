"""Regression for exact PR-head CI source selection."""

from pathlib import Path


def test_ci_test_job_checks_out_the_exact_pull_request_head():
    """Coverage evidence must be tied to the immutable source commit under review."""
    workflow = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    test_job = workflow.split("  release-evidence:", 1)[0]
    checkout_step = test_job.split("      - name: Check out repository", 1)[1].split(
        "      - name:", 1
    )[0]
    assert "ref: ${{ github.event.pull_request.head.sha || github.sha }}" in checkout_step
