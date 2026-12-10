from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_ci_checks_exact_pr_head_and_both_coverage_gates_before_container_build():
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

    checkout = workflow.split("- name: Check out exact reviewed source", 1)[1].split(
        "- name: Set up Python", 1
    )[0]
    assert "github.event.pull_request.head.sha || github.sha" in checkout

    pytest_gate = workflow.split("- name: Run test suite with coverage threshold", 1)[1].split(
        "- name: Independently enforce rounded coverage threshold", 1
    )[0]
    assert "--cov=career_agent_ai" in pytest_gate
    assert "--cov-fail-under=90" in pytest_gate

    independent_gate = workflow.split(
        "- name: Independently enforce rounded coverage threshold", 1
    )[1].split("- name: Build candidate container for this exact source", 1)[0]
    assert "if: always() && !cancelled()" in independent_gate
    assert "python -m coverage report --precision=2 --fail-under=90" in independent_gate

    docker_gate = workflow.split(
        "- name: Build candidate container for this exact source", 1
    )[1].split("- name: ", 1)[0]
    assert "docker build --tag careeragentai:candidate ." in docker_gate
    assert "docker build --tag careeragentai:candidate ." in docker_gate

    assert workflow.index("- name: Run test suite with coverage threshold") < workflow.index(
        "- name: Independently enforce rounded coverage threshold"
    ) < workflow.index("- name: Build candidate container for this exact source")
