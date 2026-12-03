from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_ci_checks_exact_pr_head_and_both_coverage_gates_before_container_build():
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

    checkout = workflow.split("- name: Check out repository", 1)[1].split(
        "- name: Set up Python", 1
    )[0]
    assert "github.event.pull_request.head.sha || github.sha" in checkout

    pytest_gate = workflow.split("- name: Run test suite", 1)[1].split(
        "- name: Run independent coverage threshold", 1
    )[0]
    assert "--cov=career_agent_ai" in pytest_gate
    assert "--cov-fail-under=90" in pytest_gate

    independent_gate = workflow.split(
        "- name: Run independent coverage threshold", 1
    )[1].split("- name: Build candidate service container", 1)[0]
    assert "if: always() && !cancelled()" in independent_gate
    assert "python -m coverage report --precision=2 --fail-under=90" in independent_gate

    docker_gate = workflow.split(
        "- name: Build candidate service container", 1
    )[1].split("- name: ", 1)[0]
    assert "if: github.event_name == 'pull_request'" in docker_gate
    assert "docker build --tag careeragentai:candidate ." in docker_gate

    assert workflow.index("- name: Run test suite") < workflow.index(
        "- name: Run independent coverage threshold"
    ) < workflow.index("- name: Build candidate service container")
