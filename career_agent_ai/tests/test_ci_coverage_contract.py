from __future__ import annotations

from pathlib import Path


def test_ci_runs_independent_coverage_gate_after_pytest_even_on_failure():
    """The CLI coverage gate remains mandatory even when pytest reports failures."""
    root = Path(__file__).resolve().parents[2]
    workflow = (root / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

    pytest_step = workflow.index("      - name: Run test suite")
    pytest_id = workflow.index("        id: pytest", pytest_step)
    pytest_command = workflow.index("--cov-fail-under=90", pytest_id)
    coverage_step = workflow.index(
        "      - name: Enforce independent coverage threshold", pytest_command
    )
    coverage_condition = workflow.index(
        "if: always() && !cancelled() && steps.pytest.outcome != 'skipped'",
        coverage_step,
    )
    coverage_command = workflow.index(
        "python -m coverage report --precision=2 --fail-under=90",
        coverage_condition,
    )

    assert pytest_step < pytest_id < pytest_command < coverage_step
    assert coverage_step < coverage_condition < coverage_command
