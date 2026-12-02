"""Regression test for the independent repository coverage gate."""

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



def test_ci_checks_out_the_exact_pull_request_head_before_coverage():
    workflow = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    checkout_step = workflow.index("      - name: Check out repository")
    python_step = workflow.index("      - name: Set up Python")
    checkout = workflow[checkout_step:python_step]
    assert "ref: ${{ github.event.pull_request.head.sha || github.sha }}" in checkout
    assert checkout_step < workflow.index("      - name: Run test suite")
