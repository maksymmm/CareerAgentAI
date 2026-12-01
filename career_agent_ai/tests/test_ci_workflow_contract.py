"""Contract tests for the repository's mandatory CI coverage gates."""

from pathlib import Path


def test_independent_coverage_gate_runs_after_pytest_even_when_tests_fail():
    """Keep the CLI threshold independent from pytest-cov's own threshold."""
    workflow = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    pytest_step = workflow.index("- name: Run test suite")
    coverage_step = workflow.index("- name: Verify independent coverage threshold")
    release_job = workflow.index("  release-evidence:")

    assert pytest_step < coverage_step < release_job
    assert "if: always() && !cancelled()" in workflow[coverage_step:release_job]
    assert (
        "python -m coverage report --precision=2 --fail-under=90"
        in workflow[coverage_step:release_job]
    )
    assert "--cov-fail-under=90" in workflow[pytest_step:coverage_step]
