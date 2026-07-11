from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from zwicky.core import Store, create_sample, generate_configs, iter_feasible_configs, set_cca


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
