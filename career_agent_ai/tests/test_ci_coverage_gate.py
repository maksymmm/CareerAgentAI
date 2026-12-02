from pathlib import Path


def test_ci_runs_independent_coverage_gate_after_pytest():
    """Protect the independent coverage threshold from workflow regressions."""
    workflow = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    pytest_start = workflow.index("      - name: Run test suite")
    coverage_start = workflow.index("      - name: Run independent coverage threshold")
    release_start = workflow.index("  release-evidence:")
    pytest_step = workflow[pytest_start:coverage_start]
    coverage_step = workflow[coverage_start:release_start]

    assert pytest_start < coverage_start < release_start
    assert "id: pytest" in pytest_step
    assert "--cov-fail-under=90" in pytest_step
    assert (
        "if: always() && !cancelled() && steps.pytest.outcome != 'skipped'"
        in coverage_step
    )
    assert (
        "python -m coverage report --precision=2 --fail-under=90"
        in coverage_step
    )

from pathlib import Path


def test_ci_runs_independent_coverage_gate_after_pytest():
    """Protect the independent coverage threshold from workflow regressions."""
    workflow = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    pytest_start = workflow.index("      - name: Run test suite")
    coverage_start = workflow.index("      - name: Run independent coverage threshold")
    release_start = workflow.index("  release-evidence:")
    pytest_step = workflow[pytest_start:coverage_start]
    coverage_step = workflow[coverage_start:release_start]

    assert pytest_start < coverage_start < release_start
    assert "id: pytest" in pytest_step
    assert "--cov-fail-under=90" in pytest_step
    assert (
        "if: always() && !cancelled() && steps.pytest.outcome != 'skipped'"
        in coverage_step
    )
    assert (
        "python -m coverage report --precision=2 --fail-under=90"
        in coverage_step
    )


def test_ci_test_job_checks_out_the_exact_pull_request_head():
    """The pytest and coverage results must identify the reviewed source commit."""
    workflow = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    checkout_start = workflow.index("      - name: Check out exact PR head")
    python_start = workflow.index("      - name: Set up Python")
    checkout_step = workflow[checkout_start:python_start]

    assert "github.event.pull_request.head.sha || github.sha" in checkout_step
