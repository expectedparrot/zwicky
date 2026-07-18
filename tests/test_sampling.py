from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from zwicky.core import (
    Store,
    add_dimension,
    analyze_utility_results,
    build_utility_assessment,
    create_sample,
    generate_configs,
    iter_feasible_configs,
    report_template,
    set_cca,
    ZwickyError,
)


REPO_ROOT = Path(__file__).resolve().parents[1]


def run_cli(cwd: Path, *args: str) -> dict | list:
    result = subprocess.run(
        [sys.executable, "-m", "zwicky", *args],
        cwd=cwd,
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
        check=True,
        text=True,
        capture_output=True,
    )
    return json.loads(result.stdout)


def build_small_project(tmp_path: Path) -> tuple[Path, Store]:
    run_cli(tmp_path, "init", "Sampler", "--problem", "Choose concepts to assess")
    project = tmp_path / "sampler"
    run_cli(project, "dim", "add", "mechanism", "--values", "uv,filter,reminder")
    run_cli(project, "dim", "add", "audience", "--values", "parents,athletes")
    run_cli(project, "dim", "add", "form", "--values", "cap,built in")
    store = Store.open(project)
    set_cca(store, "mechanism.filter", "form.cap", "incompatible", "Filter needs inline path")
    set_cca(store, "mechanism.uv", "audience.parents", "tension", "Needs safety messaging")
    return project, store


def test_iter_feasible_configs_matches_generate_configs(tmp_path: Path) -> None:
    _, store = build_small_project(tmp_path)

    streamed = list(iter_feasible_configs(store))
    generated = generate_configs(store)

    assert [cfg["id"] for cfg in streamed] == [cfg["id"] for cfg in generated]
    assert len(generated) == 10
    assert all(
        not {"mechanism.filter", "form.cap"}.issubset(set(cfg["values"]))
        for cfg in generated
    )


def test_cca_plot_writes_triangular_svg_and_data(tmp_path: Path) -> None:
    project, _ = build_small_project(tmp_path)

    plotted = run_cli(
        project,
        "cca",
        "plot",
        "--output",
        "writeup/cca.svg",
        "--mode",
        "assessment",
    )

    output = project / "writeup" / "cca.svg"
    data = project / "writeup" / "cca.cca.json"
    assert plotted["path"] == str(output)
    assert plotted["dimensions"] == 3
    assert plotted["counts"]["incompatible"] == 1
    assert plotted["counts"]["tension"] == 1
    assert output.read_text(encoding="utf-8").startswith("<?xml")
    payload = json.loads(data.read_text(encoding="utf-8"))
    assert {item["reason"] for item in payload["judgments"]} == {
        "Filter needs inline path",
        "Needs safety messaging",
    }


def test_random_sample_is_reproducible_and_exportable(tmp_path: Path) -> None:
    project, store = build_small_project(tmp_path)

    first = create_sample(store, "random", size=4, seed=123)
    second = create_sample(store, "random", size=4, seed=123)

    assert first["id"] == second["id"]
    assert first["size"] == 4
    assert first["candidate_source"]["kind"] == "implicit-uniform"
    assert first["candidate_source"]["candidate_count"] == 4
    assert first["diagnostics"]["theoretical_count"] == 12
    assert first["diagnostics"]["implicit_space"] is True
    assert len(store.samples()) == 1
    assert run_cli(project, "status")["stats"]["samples"] == 1

    exported = run_cli(project, "sample", "export", first["id"], "--path", "assessment.json")
    payload = json.loads((project / "assessment.json").read_text(encoding="utf-8"))
    assert exported["sample"] == first["id"]
    assert payload["id"] == first["id"]


def test_implicit_random_sample_handles_ten_billion_configurations(tmp_path: Path) -> None:
    store = Store.create("huge", "Sample a huge implicit space", tmp_path)
    for index in range(10):
        add_dimension(store, f"Dimension {index}", [f"Value {value}" for value in range(10)])

    sample = create_sample(store, "random", size=25, seed=99, max_attempts=100)

    assert sample["size"] == 25
    assert sample["diagnostics"]["theoretical_count"] == 10_000_000_000
    assert sample["diagnostics"]["attempts"] == 25
    assert sample["diagnostics"]["acceptance_rate"] == 1
    assert len({config["id"] for config in sample["configurations"]}) == 25


def test_config_generation_refuses_to_write_past_cap(tmp_path: Path) -> None:
    store = Store.create("capped", "Protect materialization", tmp_path)
    for index in range(4):
        add_dimension(store, f"Dimension {index}", [f"Value {value}" for value in range(5)])

    try:
        generate_configs(store, max_configs=50)
    except ZwickyError as exc:
        assert "materialization limit of 50" in str(exc)
        assert "nothing was written" in str(exc)
    else:
        raise AssertionError("Expected the materialization cap to reject the universe")
    assert store.configs() == []


def test_coverage_sample_reports_pair_coverage(tmp_path: Path) -> None:
    project, store = build_small_project(tmp_path)

    sample = create_sample(store, "coverage", size=4, seed=7)

    assert sample["method"] == "coverage"
    assert sample["strength"] == 2
    assert sample["diagnostics"]["actual_size"] == 4
    assert sample["diagnostics"]["pair_coverage"] > 0

    listed = run_cli(project, "sample", "list")
    assert listed[0]["id"] == sample["id"]

    stats = run_cli(project, "sample", "stats", sample["id"])
    assert stats["diagnostics"]["feasible_pair_count"] >= stats["diagnostics"]["pairs_covered"]


def test_utility_assessment_builds_from_sample(tmp_path: Path) -> None:
    project, store = build_small_project(tmp_path)
    run_cli(
        project,
        "stakeholders",
        "add",
        "--name",
        "Customer",
        "--description",
        "Buyer deciding whether a configuration solves a concrete job.",
        "--kind",
        "customer",
    )
    sample = create_sample(store, "coverage", size=3, seed=11)

    assessment = run_cli(project, "utility", "build", "--sample", sample["id"], "--scale", "5")

    assert assessment["id"].startswith("utility-")
    assert assessment["type"] == "utility"
    assert assessment["scale"] == 5
    assert assessment["source"] == sample["id"]
    assert assessment["configurations"] == 3
    assert assessment["run_contract"]["owner"] == "agent"
    assert assessment["run_command"].startswith("edsl run ")
    assert "--output" in assessment["run_command"]
    assert any("utility ingest" in step for step in assessment["next_steps"])
    assessment_path = project / ".zwicky" / "utility" / "assessments" / assessment["id"]
    assert (assessment_path / "manifest.json").exists()
    assert (assessment_path / "agent_list.ep").exists()
    assert (assessment_path / "scenario_list.ep").exists()
    assert (assessment_path / "survey.ep").exists()
    assert (assessment_path / "jobs.ep").exists()
    assert "preview" not in assessment


def test_utility_assessment_shards_scenario_jobs(tmp_path: Path) -> None:
    project, store = build_small_project(tmp_path)
    run_cli(
        project,
        "stakeholders",
        "add",
        "--name",
        "Customer",
        "--description",
        "Buyer choosing a configuration.",
    )
    sample = create_sample(store, "coverage", size=3, seed=17)

    assessment = run_cli(
        project,
        "utility",
        "build",
        "--sample",
        sample["id"],
        "--rationale",
        "none",
        "--batch-size",
        "2",
    )

    assessment_path = project / ".zwicky" / "utility" / "assessments" / assessment["id"]
    assert assessment["questions"] == 1
    assert assessment["shards"] == 2
    assert assessment["expected_jobs"] == 3
    assert assessment["run_command"] is None
    assert len(assessment["run_commands"]) == 2
    assert (assessment_path / "jobs-0001.ep").exists()
    assert (assessment_path / "jobs-0002.ep").exists()


def test_utility_analysis_and_report_from_results(tmp_path: Path) -> None:
    project, store = build_small_project(tmp_path)
    run_cli(
        project,
        "stakeholders",
        "add",
        "--name",
        "Customer",
        "--description",
        "Buyer deciding whether a configuration solves a concrete job.",
        "--kind",
        "customer",
    )
    sample = create_sample(store, "coverage", size=2, seed=13)
    assessment = build_utility_assessment(store, sample_ref=sample["id"], scale=5)
    cfg_a, cfg_b = assessment["configuration_ids"]

    class FakeResults:
        def to_dicts(self):
            return [
                {
                    "stakeholder_name": "Customer",
                    f"utility_{cfg_a}": 5,
                    f"rationale_{cfg_a}": "Strong fit for the buyer.",
                    f"utility_{cfg_b}": 2,
                    f"rationale_{cfg_b}": "Harder to adopt.",
                }
            ]

    analyzed = analyze_utility_results(store, assessment["id"], results=FakeResults())
    analysis = json.loads(Path(analyzed["path"]).read_text(encoding="utf-8"))
    assert analysis["top_configurations"][0]["config_id"] == cfg_a
    assert analysis["top_configurations"][0]["mean_score"] == 5
    assert analysis["value_rollups"]

    template = report_template(store)
    assert template["target_file"] == "writeup/report.md"
    assert "## Stakeholder Utility Findings" in template["template"]
    assert assessment["id"] in template["template"]


def test_utility_analysis_accepts_long_scenario_rows(tmp_path: Path) -> None:
    project, store = build_small_project(tmp_path)
    run_cli(
        project,
        "stakeholders",
        "add",
        "--name",
        "Customer",
        "--description",
        "Buyer choosing a configuration.",
    )
    sample = create_sample(store, "coverage", size=2, seed=19)
    assessment = build_utility_assessment(store, sample_ref=sample["id"], scale=5, rationale="none")
    cfg_a, cfg_b = assessment["configuration_ids"]

    class FakeResults:
        def to_dicts(self):
            return [
                {
                    "scenario.config_id": cfg_a,
                    "answer.utility": 5,
                    "agent.stakeholder_name": "Customer",
                    "agent.agent_name": "customer-1",
                },
                {
                    "scenario.config_id": cfg_b,
                    "answer.utility": 2,
                    "agent.stakeholder_name": "Customer",
                    "agent.agent_name": "customer-1",
                },
            ]

    analyzed = analyze_utility_results(store, assessment["id"], results=FakeResults())
    analysis = json.loads(Path(analyzed["path"]).read_text(encoding="utf-8"))
    assessment_path = Path(analyzed["path"]).parent
    assert analysis["top_configurations"][0]["config_id"] == cfg_a
    assert analysis["completed_jobs"] == 2
    assert analysis["completion_rate"] == 1
    assert Path(analysis["ranking"]) == assessment_path / "ranking.jsonl"
    assert Path(analysis["scores"]) == assessment_path / "scores.jsonl"


def test_multi_criterion_pareto_plot_and_portfolio(tmp_path: Path) -> None:
    project, store = build_small_project(tmp_path)
    run_cli(
        project,
        "stakeholders",
        "add",
        "--name",
        "Customer",
        "--description",
        "Buyer choosing a configuration.",
    )
    run_cli(
        project,
        "criteria",
        "add",
        "Purchase intent",
        "--question",
        "How likely are you to purchase this configuration?",
    )
    run_cli(
        project,
        "criteria",
        "add",
        "Operational complexity",
        "--question",
        "How operationally complex is this configuration?",
        "--direction",
        "minimize",
    )
    sample = create_sample(store, "coverage", size=4, seed=23)
    assessment = build_utility_assessment(
        store,
        sample_ref=sample["id"],
        scale=7,
        rationale="none",
        criterion_refs=["purchase_intent", "operational_complexity"],
    )
    assert [item["id"] for item in assessment["criteria"]] == [
        "purchase_intent",
        "operational_complexity",
    ]
    assert assessment["questions"] == 2
    config_ids = assessment["configuration_ids"]
    score_pairs = [(7, 6), (6, 3), (4, 5), (5, 2)]

    class FakeResults:
        def to_dicts(self):
            return [
                {
                    "scenario.config_id": config_id,
                    "answer.purchase_intent": purchase,
                    "answer.operational_complexity": complexity,
                    "agent.stakeholder_name": "Customer",
                    "agent.agent_name": "customer-1",
                }
                for config_id, (purchase, complexity) in zip(config_ids, score_pairs)
            ]

    analyzed = analyze_utility_results(store, assessment["id"], results=FakeResults())
    analysis = json.loads(Path(analyzed["path"]).read_text(encoding="utf-8"))
    assert analysis["completed_scores"] == 8
    assert analysis["completion_rate"] == 1
    assert analysis["top_configurations"][0]["criterion_means"]

    plotted = run_cli(
        project,
        "utility",
        "plot",
        assessment["id"],
        "--type",
        "pareto",
        "--x",
        "purchase-intent",
        "--y",
        "operational-complexity",
        "--output",
        "writeup/pareto.svg",
    )
    assert plotted["frontier_count"] == 3
    assert (project / "writeup" / "pareto.svg").exists()
    assert (project / "writeup" / "pareto.pareto.json").exists()

    portfolio = run_cli(
        project,
        "utility",
        "portfolio",
        assessment["id"],
        "--criteria",
        "purchase-intent,operational-complexity",
        "--size",
        "2",
    )
    assert portfolio["size"] == 2
    assert all(item["frontier"] for item in portfolio["configurations"])
