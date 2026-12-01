from pathlib import Path
import re


def test_ci_has_independent_coverage_cli_gate_after_pytest():
    workflow = (
        Path(__file__).resolve().parents[2] / ".github" / "workflows" / "ci.yml"
    ).read_text(encoding="utf-8")
    pytest_step = re.search(
        r"(?ms)^      - name: Run test suite\n(?P<body>.*?)(?=^      - name: |^  [a-zA-Z0-9_-]+:)",
        workflow,
    )
    coverage_step = re.search(
        r"(?ms)^      - name: Verify independent coverage threshold\n"
        r"(?P<body>.*?)(?=^      - name: |^  [a-zA-Z0-9_-]+:)",
        workflow,
    )
    assert pytest_step is not None
    assert "--cov-fail-under=90" in pytest_step.group("body")
    assert coverage_step is not None
    assert "if: always() && !cancelled()" in coverage_step.group("body")
    assert "python -m coverage report --precision=2 --fail-under=90" in coverage_step.group("body")
    assert workflow.index("Run test suite") < workflow.index(
        "Verify independent coverage threshold"
    )
