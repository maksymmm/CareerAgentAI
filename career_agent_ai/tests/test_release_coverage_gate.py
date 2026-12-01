"""Repository CI contract for the independent coverage threshold."""

from __future__ import annotations

from pathlib import Path


def test_ci_runs_independent_coverage_threshold_even_after_pytest_failure() -> None:
    workflow_path = (
        Path(__file__).resolve().parents[2] / ".github" / "workflows" / "ci.yml"
    )
    workflow = workflow_path.read_text(encoding="utf-8")

    assert "id: pytest" in workflow
    assert "name: Run independent coverage threshold" in workflow
    assert (
        "if: always() && !cancelled() && steps.pytest.outcome != 'skipped'"
        in workflow
    )
    assert "python -m coverage report --precision=2 --fail-under=90" in workflow
    assert workflow.index("name: Run independent coverage threshold") > workflow.index(
        "name: Run test suite"
    )
