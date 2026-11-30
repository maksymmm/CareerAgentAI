"""Regression tests for the repository's required CI coverage gates."""

from pathlib import Path


def test_ci_runs_pytest_and_independent_coverage_threshold():
    workflow = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    pytest_step = workflow.index("      - name: Run test suite")
    independent_step = workflow.index(
        "      - name: Run independent coverage threshold"
    )
    assert pytest_step < independent_step
    assert "        id: pytest" in workflow
    assert "--cov-fail-under=90" in workflow
    assert (
        "if: always() && !cancelled() && steps.pytest.outcome != 'skipped'"
        in workflow
    )
    assert "python -m coverage report --precision=2 --fail-under=90" in workflow
