from pathlib import Path


def test_ci_runs_independent_coverage_threshold_after_pytest_even_on_failure():
    workflow = (
        Path(__file__).resolve().parents[2] / ".github" / "workflows" / "ci.yml"
    ).read_text(encoding="utf-8")
    pytest_step = workflow.index("      - name: Run test suite")
    coverage_step = workflow.index(
        "      - name: Run independent coverage threshold"
    )
    release_step = workflow.index("\n  release-evidence:", coverage_step)
    assert pytest_step < coverage_step < release_step
    pytest_block = workflow[pytest_step:coverage_step]
    assert "id: pytest" in pytest_block
    coverage_block = workflow[coverage_step:release_step]
    assert "if: always() && !cancelled() && steps.pytest.outcome != 'skipped'" in coverage_block
    assert "python -m coverage report --precision=2 --fail-under=90" in coverage_block
