"""Protect the independent two-decimal coverage gate in GitHub Actions."""

from pathlib import Path


def test_ci_runs_independent_coverage_threshold_after_pytest():
    workflow = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    pytest_step = workflow.index("      - name: Run test suite")
    coverage_step = workflow.index("      - name: Run independent coverage threshold")
    assert pytest_step < coverage_step
    assert "        id: pytest" in workflow
    assert "--cov-fail-under=90" in workflow
    assert "if: always() && !cancelled() && steps.pytest.outcome != 'skipped'" in workflow
    assert "python -m coverage report --precision=2 --fail-under=90" in workflow
