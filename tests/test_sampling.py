from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from zwicky.core import (
    Store,
    analyze_utility_results,
    build_utility_assessment,
    create_sample,
    generate_configs,
    iter_feasible_configs,
    render_utility_report,
    set_cca,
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


def test_random_sample_is_reproducible_and_exportable(tmp_path: Path) -> None:
    project, store = build_small_project(tmp_path)

    first = create_sample(store, "random", size=4, seed=123)
    second = create_sample(store, "random", size=4, seed=123)

    assert first["id"] == second["id"]
    assert first["size"] == 4
    assert first["candidate_source"]["candidate_count"] == 10
    assert len(store.samples()) == 1
    assert run_cli(project, "status")["stats"]["samples"] == 1

    exported = run_cli(project, "sample", "export", first["id"], "--path", "assessment.json")
    payload = json.loads((project / "assessment.json").read_text(encoding="utf-8"))
    assert exported["sample"] == first["id"]
    assert payload["id"] == first["id"]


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
    assert (project / "utility-assessment.html").exists()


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

    rendered = render_utility_report(store, assessment["id"], "utility-results.html")
    html = Path(rendered["path"]).read_text(encoding="utf-8")
    assert "Utility Results" in html
    assert "Mean utility: 5" in html
    assert "Strong fit for the buyer." in html
