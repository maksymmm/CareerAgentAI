from pathlib import Path


def test_ci_runs_independent_coverage_gate_after_the_full_pytest_suite():
    workflow = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    pytest_step = workflow.index("- name: Run test suite")
    independent_gate = workflow.index(
        "python -m coverage report --precision=2 --fail-under=90"
    )

    assert "id: pytest" in workflow[pytest_step - 40 : pytest_step + 120]
    assert independent_gate > pytest_step
    assert (
        "if: always() && !cancelled() && steps.pytest.outcome != 'skipped'"
        in workflow
    )
