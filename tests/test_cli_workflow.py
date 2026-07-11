from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from zwicky.core import Store, render_edsl_results_summary


REPO_ROOT = Path(__file__).resolve().parents[1]


def run_cli(cwd: Path, *args: str) -> dict | list:
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
    result = subprocess.run(
        [sys.executable, "-m", "zwicky", *args],
        cwd=cwd,
        env=env,
        check=True,
        text=True,
        capture_output=True,
    )
    return json.loads(result.stdout)


def test_project_workflow_prunes_incompatible_configs(tmp_path: Path) -> None:
    init = run_cli(tmp_path, "init", "Smart Bottle", "--problem", "Design a smart water bottle")
    project = tmp_path / "smart-bottle"
    assert init["project"] == str(project / ".zwicky")
    assert init["project_dir"] == str(project)
    assert f'zwicky -C "{project}" guide' == init["next_command"]
    assert (project / ".zwicky" / "project.json").exists()

    run_cli(tmp_path, "-C", str(project), "dim", "add", "mechanism", "--values", "uv light,filter")
    run_cli(tmp_path, "dim", "add", "user", "--values", "parents,athletes", "-C", str(project))
    run_cli(tmp_path, "-C", str(project), "dim", "add", "form", "--values", "built in,clip on")

    run_cli(
        tmp_path,
        "-C",
        str(project),
        "cca",
        "set",
        "mechanism.filter",
        "form.clip-on",
        "--verdict",
        "incompatible",
        "--reason",
        "Needs inline water path",
    )
    run_cli(
        tmp_path,
        "-C",
        str(project),
        "cca",
        "set",
        "uv light",
        "parents",
        "--verdict",
        "tension",
        "--reason",
        "Needs careful safety messaging",
    )

    configs = run_cli(tmp_path, "-C", str(project), "config", "generate")
    assert len(configs) == 6
    assert all(
        not {"mechanism.filter", "form.clip-on"}.issubset(set(config["values"]))
        for config in configs
    )
    assert any(config["tensions"] for config in configs)

    chosen = configs[0]["id"]
    promoted = run_cli(tmp_path, "-C", str(project), "config", "promote", chosen)
    assert promoted["promising"] is True

    regenerated = run_cli(tmp_path, "-C", str(project), "config", "generate")
    assert next(config for config in regenerated if config["id"] == chosen)["promising"] is True

    promising = run_cli(tmp_path, "-C", str(project), "config", "list", "--promising")
    assert [config["id"] for config in promising] == [chosen]

    report = run_cli(tmp_path, "-C", str(project), "report", "html", "--path", "report.html")
    report_path = project / "report.html"
    assert report["path"] == str(report_path)
    assert report["format"] == "html"
    assert report["promising"] == 1
    html = report_path.read_text(encoding="utf-8")
    assert "<!doctype html>" in html
    assert "Design a smart water bottle" in html
    assert "Expected Parrot" in html
    assert "Executive Summary" in html
    assert "Recommended Concepts" in html
    assert "Needs inline water path" in html
    assert "structured design-space exploration" in html
    assert "Methodology" in html

    memo = run_cli(tmp_path, "-C", str(project), "report", "memo", "--path", "memo.md")
    memo_path = project / "memo.md"
    assert memo["path"] == str(memo_path)
    assert memo["format"] == "memo"
    assert memo["promising"] == 1
    memo_text = memo_path.read_text(encoding="utf-8")
    assert "## Recommendation" in memo_text
    assert "Methodology In Plain English" in memo_text
    assert "Executive Interpretation" in memo_text
    assert "structured method for exploring complex" in memo_text
    assert "not presented as a final answer" in memo_text
    assert "Lead Package Rationale" in memo_text
    assert "Recommended Concepts" in memo_text
    assert "Stakeholder Perspective Evidence" in memo_text
    assert "fixed scope > subscription > success fee" in memo_text
    assert "Validation Plan" in memo_text
    assert "Open Questions" in memo_text
    assert "Concept 1:" in memo_text
    assert "Needs careful safety messaging" in memo_text

    hidden_cwd = subprocess.run(
        [sys.executable, "-m", "zwicky", "status"],
        cwd=project / ".zwicky",
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
        text=True,
        capture_output=True,
    )
    assert hidden_cwd.returncode == 2
    assert "No .zwicky project found" in hidden_cwd.stderr

    hidden_cwd_with_project = subprocess.run(
        [sys.executable, "-m", "zwicky", "-C", str(project), "status"],
        cwd=project / ".zwicky",
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
        text=True,
        capture_output=True,
    )
    assert hidden_cwd_with_project.returncode == 0


def test_stakeholder_edsl_artifacts(tmp_path: Path) -> None:
    run_cli(tmp_path, "init", "Stakeholder Eval", "--problem", "Evaluate Upwork agent packaging")
    project = tmp_path / "stakeholder-eval"
    run_cli(project, "dim", "add", "buyer", "--values", "small business,enterprise")
    run_cli(project, "dim", "add", "package", "--values", "fixed scope,subscription,success fee")

    customer = run_cli(
        project,
        "stakeholders",
        "add",
        "--name",
        "Small business customer",
        "--description",
        "A time-constrained buyer comparing agent packages for concrete work outcomes.",
        "--kind",
        "customer segment",
    )
    assert customer["id"] == "small-business-customer"
    run_cli(
        project,
        "stakeholders",
        "add",
        "--name",
        "Internal engineering",
        "--description",
        "Engineering team responsible for supportability, implementation effort, and quality controls.",
        "--kind",
        "internal team",
    )
    stakeholders = run_cli(project, "stakeholders", "list")
    assert len(stakeholders) == 2

    artifacts = run_cli(project, "edsl", "build")
    assert artifacts["stakeholders"] == 2
    assert artifacts["dimensions"] == 2
    assert artifacts["questions"] == 4
    assert artifacts["save_format"] == "edsl_git_ep"
    assert (project / ".zwicky" / "edsl" / "manifest.json").exists()
    assert (project / ".zwicky" / "edsl" / "agent_list.ep").exists()
    assert (project / ".zwicky" / "edsl" / "scenario_list.ep").exists()
    assert (project / ".zwicky" / "edsl" / "survey.ep").exists()
    assert (project / ".zwicky" / "edsl" / "jobs.ep").exists()
    assert (project / "stakeholder-perspectives.html").exists()


def test_stakeholder_results_html_renders_rankings(tmp_path: Path) -> None:
    run_cli(tmp_path, "init", "Ranking View", "--problem", "Choose a package")
    project = tmp_path / "ranking-view"
    run_cli(project, "dim", "add", "package", "--values", "fixed scope,subscription")

    class FakeResults:
        def to_dicts(self):
            return [
                {
                    "stakeholder_name": "Customer",
                    "stakeholder_kind": "customer",
                    "stakeholder_description": "Wants clarity.",
                    "rank_package": [0, 1],
                    "rank_package_question_options": ["fixed scope", "subscription"],
                    "rank_package_comment": "Fixed scope is clearer.",
                    "reason_package": "The buyer wants predictable scope before committing.",
                }
            ]

    rendered = render_edsl_results_summary(Store.open(project), FakeResults(), "stakeholder-results.html")
    html = Path(rendered["path"]).read_text(encoding="utf-8")
    assert "Overall Ranking" in html
    assert "Ranking Matrix" in html
    assert "First-Choice Summary" in html
    assert "Stakeholder Detail" in html
    assert "fixed scope" in html
    assert "&gt;" in html
    assert "Fixed scope is clearer." in html


def test_guide_and_status_report_next_steps(tmp_path: Path) -> None:
    empty_guide = run_cli(tmp_path, "guide")
    assert empty_guide["phase"] == "define_problem"
    assert "init" in empty_guide["next_command"]
    assert empty_guide["method"]["name"] == "General Morphological Analysis"
    assert "zwicky -C <project-dir> dim add" in empty_guide["cli"]["golden_path"][2]
    assert "zwicky add-dim" in empty_guide["cli"]["avoid"][0]
    assert empty_guide["method"]["references"]
    assert empty_guide["interaction"]["default_mode"] == "Iterative approval"
    assert "internal tool name" in empty_guide["report_writing"]["rules"][0]
    assert any("stakeholder ranking evidence" in rule for rule in empty_guide["report_writing"]["rules"])
    assert empty_guide["report_writing"]["stakeholder_ranking_sections"]
    assert empty_guide["guidance"]["agent_instructions"]
    assert empty_guide["guidance"]["clarifying_questions"]

    run_cli(tmp_path, "init", "Feature Ideas", "--problem", "Design a better onboarding flow")
    project = tmp_path / "feature-ideas"

    guide = run_cli(project, "guide")
    assert guide["phase"] == "identify_dimensions"
    assert "dim add" in guide["next_command"]
    assert "axes" in guide["guidance"]["goal"]
    assert guide["guidance"]["proposal_prompt"]["response_options"][-1].startswith("yolo mode")

    run_cli(project, "dim", "add", "audience", "--values", "admins,users")
    run_cli(project, "dim", "add", "surface", "--values", "email,app")

    guide = run_cli(project, "guide")
    assert guide["phase"] == "cross_consistency_assessment"
    assert "proposed eliminations" in " ".join(guide["guidance"]["agent_instructions"])

    status = run_cli(project, "status")
    assert status["stats"]["dimensions"] == 2
    assert status["stats"]["values"] == 4
    assert status["stats"]["cca_gaps"] == 4
    assert status["stats"]["samples"] == 0


def test_complete_guide_points_to_memo_report(tmp_path: Path) -> None:
    run_cli(tmp_path, "init", "Complete", "--problem", "Pick a launch package")
    project = tmp_path / "complete"
    run_cli(project, "dim", "add", "audience", "--values", "admins")
    run_cli(project, "dim", "add", "surface", "--values", "app")
    run_cli(project, "cca", "set", "audience.admins", "surface.app", "--verdict", "ok")
    configs = run_cli(project, "config", "generate")
    run_cli(project, "config", "promote", configs[0]["id"])

    complete_guide = run_cli(project, "guide")
    assert complete_guide["phase"] == "complete"
    assert complete_guide["next_command"] == "zwicky report memo --path memo.md"


def test_large_generated_space_guides_to_sample_before_promotion(tmp_path: Path) -> None:
    run_cli(tmp_path, "init", "Sample Guide", "--problem", "Choose concepts to assess")
    project = tmp_path / "sample-guide"
    run_cli(project, "dim", "add", "a", "--values", "a1,a2,a3,a4")
    run_cli(project, "dim", "add", "b", "--values", "b1,b2,b3")
    run_cli(project, "dim", "add", "c", "--values", "c1,c2")
    for gap in run_cli(project, "cca", "gaps"):
        run_cli(project, "cca", "set", gap["a"], gap["b"], "--verdict", "ok")
    run_cli(project, "config", "generate")

    guide = run_cli(project, "guide")
    assert guide["phase"] == "create_sample"
    assert guide["next_command"] == "zwicky sample create --method coverage --size 30 --seed 123"
    assert "assessment plan" in guide["guidance"]["goal"]

    sample = run_cli(project, "sample", "create", "--method", "coverage", "--size", "8", "--seed", "123")
    guide_after_sample = run_cli(project, "guide")
    assert sample["id"].startswith("sample-")
    assert guide_after_sample["phase"] == "select_promising"
    assert guide_after_sample["stats"]["samples"] == 1


def test_ambiguous_bare_values_fail(tmp_path: Path) -> None:
    run_cli(tmp_path, "init", "Ambiguous", "--problem", "Test ambiguity")
    project = tmp_path / "ambiguous"
    run_cli(project, "dim", "add", "channel", "--values", "app,email")
    run_cli(project, "dim", "add", "surface", "--values", "app,web")

    result = subprocess.run(
        [sys.executable, "-m", "zwicky", "cca", "set", "app", "web", "--verdict", "ok"],
        cwd=project,
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
        text=True,
        capture_output=True,
    )
    assert result.returncode == 2
    assert "Ambiguous value reference" in result.stderr
