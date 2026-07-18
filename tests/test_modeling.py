from __future__ import annotations

import json
from pathlib import Path

from zwicky.core import (
    Store,
    add_criterion,
    add_dimension,
    add_stakeholder,
    analyze_utility_results,
    build_utility_assessment,
    create_sample,
    set_cca,
)
from zwicky.modeling import (
    create_bayesian_sample,
    create_d_optimal_sample,
    fit_bayesian_model,
)


class FakeResults:
    def __init__(self, rows: list[dict]):
        self.rows = rows

    def to_dicts(self) -> list[dict]:
        return self.rows


def build_model_project(tmp_path: Path) -> tuple[Store, list[dict], str]:
    store = Store.create("adaptive", "Optimize an adaptive product concept", tmp_path)
    add_dimension(store, "Mechanism", ["UV", "Filter", "Reminder"])
    add_dimension(store, "Audience", ["Parents", "Athletes", "Office"])
    add_dimension(store, "Form", ["Cap", "Built in", "Clip"])
    set_cca(store, "mechanism.filter", "form.clip", "incompatible", "Filter needs an inline path")
    add_stakeholder(store, "Customer twins", "Modeled buyers", "digital twin population")
    add_criterion(store, "Purchase intent", "How likely are you to purchase this?", "maximize", 1)
    initial = create_sample(store, "coverage", size=9, seed=11)
    assessment = build_utility_assessment(
        store,
        sample_ref=initial["id"],
        scale=7,
        rationale="none",
        criterion_refs=["purchase_intent"],
    )
    rows = []
    for index, config_id in enumerate(assessment["configuration_ids"]):
        rows.append(
            {
                "config_id": config_id,
                "purchase_intent": 2 + index % 5,
                "stakeholder_name": "Customer twins",
                "agent_name": "twin-1",
            }
        )
    analyze_utility_results(store, assessment["id"], results=FakeResults(rows))
    return store, initial["configurations"], assessment["id"]


def test_d_optimal_sample_reports_design_tradeoffs(tmp_path: Path) -> None:
    store, _, _ = build_model_project(tmp_path)

    sample = create_d_optimal_sample(
        store,
        size=8,
        feature_model="main-plus-pairwise",
        seed=7,
        prior_precision=1,
    )

    assert sample["method"] == "d-optimal"
    assert sample["size"] == 8
    assert sample["diagnostics"]["feature_count"] > sample["size"]
    assert sample["diagnostics"]["estimable_rank"] <= sample["size"]
    assert sample["tradeoffs"]["warnings"]
    assert "information_vs_coverage" in sample["tradeoffs"]


def test_bayesian_fit_and_adaptive_batch_exclude_observed_configs(tmp_path: Path) -> None:
    store, observed_configs, assessment_id = build_model_project(tmp_path)

    model = fit_bayesian_model(
        store,
        assessment_id,
        "purchase-intent",
        feature_model="main-effects",
        prior_precision=1,
    )
    assert model["id"].startswith("model-")
    assert model["training_configurations"] == 9
    assert Path(model["posterior"]).exists()
    assert Path(model["predictions"]).exists()
    assert "interpretability_vs_flexibility" in model["tradeoffs"]

    followup = create_bayesian_sample(
        store,
        size=5,
        model_ref=model["id"],
        acquisition="ucb",
        exploration=1.5,
        diversity=0.3,
        seed=17,
    )
    observed_ids = {config["id"] for config in observed_configs}
    followup_ids = {config["id"] for config in followup["configurations"]}
    assert followup["method"] == "bayesian"
    assert not observed_ids & followup_ids
    assert followup["diagnostics"]["unscored_candidates"] > followup["size"]
    assert followup["diagnostics"]["selected_mean_epistemic_std"] >= 0
    assert "exploration_vs_exploitation" in followup["tradeoffs"]

    followup_assessment = build_utility_assessment(
        store,
        sample_ref=followup["id"],
        scale=7,
        rationale="none",
        criterion_refs=["purchase_intent"],
    )
    followup_rows = [
        {
            "config_id": config_id,
            "purchase_intent": 3 + index % 4,
            "stakeholder_name": "Customer twins",
            "agent_name": "twin-1",
        }
        for index, config_id in enumerate(followup_assessment["configuration_ids"])
    ]
    analyze_utility_results(
        store, followup_assessment["id"], results=FakeResults(followup_rows)
    )
    refitted = fit_bayesian_model(
        store,
        [assessment_id, followup_assessment["id"]],
        "purchase-intent",
        feature_model="main-effects",
    )
    assert refitted["training_configurations"] == 14
    assert refitted["pooled_score_count"] == 14
    assert refitted["assessments"] == [assessment_id, followup_assessment["id"]]

    manifest = json.loads(
        (store.root / "models" / model["id"] / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["diagnostics"]["rmse"] >= 0
