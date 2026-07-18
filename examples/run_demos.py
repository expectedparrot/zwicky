from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
from typing import Any

from zwicky.core import (
    Store,
    add_criterion,
    add_dimension,
    add_stakeholder,
    analyze_utility_results,
    build_utility_assessment,
    generate_configs,
    select_frontier_portfolio,
    set_cca,
    write_json,
)
from zwicky.visualization import plot_cca, plot_pareto
from zwicky.modeling import create_bayesian_sample, create_d_optimal_sample, fit_bayesian_model


DEMOS: dict[str, dict[str, Any]] = {
    "hot-dog": {
        "problem": "Design a differentiated hot-dog menu concept",
        "dimensions": {
            "Bun": ["Classic", "Pretzel", "Gluten free"],
            "Sausage": ["Beef", "Chicken", "Veggie"],
            "Topping": ["Onions", "Chili", "Slaw"],
            "Service style": ["Street cart", "Fast casual", "Premium plated"],
        },
        "cca": [
            ("sausage.veggie", "topping.chili", "incompatible", "The house chili contains beef."),
            ("bun.gluten-free", "service-style.street-cart", "tension", "Separate handling is difficult in a compact cart."),
            ("bun.classic", "service-style.premium-plated", "tension", "The basic bun weakens the premium presentation."),
            ("topping.slaw", "service-style.premium-plated", "ok", "Slaw supports a composed presentation."),
        ],
        "criteria": [
            ("Purchase intent", "How likely would you be to purchase this configuration?", "maximize", 2.0),
            ("Operational complexity", "How operationally complex is this configuration?", "minimize", 1.0),
            ("Novelty", "How novel and distinctive is this configuration?", "maximize", 1.0),
        ],
        "twins": ["Traditionalists", "Adventurous diners", "Health-conscious diners"],
        "effects": {
            "purchase_intent": {"bun.classic": 0.5, "sausage.beef": 0.6, "sausage.chicken": 0.2, "topping.chili": 0.5, "service-style.fast-casual": 0.4},
            "operational_complexity": {"bun.gluten-free": 1.0, "topping.chili": 0.8, "topping.slaw": 0.4, "service-style.premium-plated": 1.5, "service-style.street-cart": -0.7},
            "novelty": {"bun.pretzel": 0.8, "bun.gluten-free": 0.5, "sausage.veggie": 0.7, "topping.slaw": 0.8, "service-style.premium-plated": 0.9},
        },
        "twin_effects": {
            "Traditionalists": {"sausage.beef": 1.0, "bun.classic": 0.8, "sausage.veggie": -1.0},
            "Adventurous diners": {"bun.pretzel": 0.8, "topping.slaw": 0.7, "service-style.premium-plated": 0.5},
            "Health-conscious diners": {"sausage.veggie": 1.1, "sausage.chicken": 0.7, "bun.gluten-free": 0.8, "topping.chili": -0.7},
        },
        "pareto": [("purchase-intent", "operational-complexity"), ("purchase-intent", "novelty")],
    },
    "shelter": {
        "problem": "Design a civil-protection shelter program",
        "dimensions": {
            "Geographic priority": ["Metropolitan", "Regional cities", "Rural"],
            "Construction": ["New build", "Retrofit", "Modular"],
            "Capacity": ["Small", "Medium", "Large"],
            "Maintenance": ["Frequent", "Current levels", "Minimal"],
            "Allocation": ["Equal access", "Risk based", "Priority of need"],
        },
        "cca": [
            ("construction.new-build", "maintenance.minimal", "incompatible", "New assets require a funded maintenance plan."),
            ("construction.modular", "capacity.large", "tension", "Large modular sites require multiple coordinated units."),
            ("geographic-priority.rural", "capacity.large", "tension", "Demand is dispersed across the rural service area."),
            ("maintenance.frequent", "construction.new-build", "ok", "The maintenance model protects the capital investment."),
        ],
        "criteria": [
            ("Protection", "How much effective protection does this program provide?", "maximize", 2.0),
            ("Deployment time", "How long would this program take to deploy?", "minimize", 1.0),
            ("Program cost", "How costly is this program to establish and sustain?", "minimize", 1.0),
            ("Equity", "How equitably does this program distribute protection?", "maximize", 1.5),
        ],
        "twins": ["Emergency managers", "Residents", "Public finance"],
        "effects": {
            "protection": {"construction.new-build": 1.0, "capacity.large": 1.0, "maintenance.frequent": 0.8, "allocation.risk-based": 0.5},
            "deployment_time": {"construction.new-build": 1.5, "construction.retrofit": 0.3, "construction.modular": -1.0, "capacity.large": 0.8},
            "program_cost": {"construction.new-build": 1.5, "construction.modular": -0.5, "capacity.large": 1.0, "maintenance.frequent": 0.8, "maintenance.minimal": -0.8},
            "equity": {"geographic-priority.regional-cities": 0.5, "geographic-priority.rural": 0.6, "allocation.equal-access": 1.0, "allocation.priority-of-need": 0.8},
        },
        "twin_effects": {
            "Emergency managers": {"allocation.risk-based": 0.8, "maintenance.frequent": 0.6, "construction.modular": 0.4},
            "Residents": {"allocation.equal-access": 0.8, "allocation.priority-of-need": 0.5, "maintenance.minimal": -0.8},
            "Public finance": {"construction.retrofit": 0.7, "construction.modular": 0.8, "capacity.large": -0.5},
        },
        "pareto": [("protection", "program-cost"), ("deployment-time", "equity")],
    },
}


class DemoResults:
    def __init__(self, rows: list[dict[str, Any]]):
        self.rows = rows

    def to_dicts(self) -> list[dict[str, Any]]:
        return self.rows


def stable_noise(*parts: str) -> float:
    digest = hashlib.sha1("|".join(parts).encode("utf-8")).digest()
    return (digest[0] / 255 - 0.5) * 0.5


def synthetic_rows(spec: dict[str, Any], configs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    criterion_ids = [criterion[0].lower().replace(" ", "_").replace("-", "_") for criterion in spec["criteria"]]
    for twin in spec["twins"]:
        for config in configs:
            values = set(config["values"])
            row: dict[str, Any] = {
                "config_id": config["id"],
                "stakeholder_name": twin,
                "agent_name": twin.lower().replace(" ", "-"),
            }
            for criterion_id in criterion_ids:
                score = 4.0
                score += sum(spec["effects"].get(criterion_id, {}).get(value, 0) for value in values)
                score += sum(spec["twin_effects"].get(twin, {}).get(value, 0) for value in values)
                score += stable_noise(twin, config["id"], criterion_id)
                row[criterion_id] = round(min(7, max(1, score)), 2)
            rows.append(row)
    return rows


def run_demo(name: str, parent: Path) -> dict[str, Any]:
    spec = DEMOS[name]
    store = Store.create(name, spec["problem"], parent)
    for dimension, values in spec["dimensions"].items():
        add_dimension(store, dimension, values)
    for value_a, value_b, verdict, reason in spec["cca"]:
        set_cca(store, value_a, value_b, verdict, reason)
    for criterion in spec["criteria"]:
        add_criterion(store, *criterion)
    for twin in spec["twins"]:
        add_stakeholder(store, twin, f"Synthetic demonstration twin representing {twin.lower()}.", "digital twin segment")

    configs = generate_configs(store)
    criterion_ids = [item["id"] for item in store.criteria()]

    # Exercise a complete adaptive loop separately from the exhaustive results
    # used for the report plots below.
    initial_sample = create_d_optimal_sample(
        store,
        size=min(30, max(12, len(configs) // 5)),
        feature_model="main-effects",
        seed=101,
    )
    initial_assessment = build_utility_assessment(
        store,
        sample_ref=initial_sample["id"],
        scale=7,
        rationale="none",
        criterion_refs=criterion_ids,
    )
    initial_config_ids = set(initial_assessment["configuration_ids"])
    initial_configs = [config for config in configs if config["id"] in initial_config_ids]
    analyze_utility_results(
        store,
        initial_assessment["id"],
        results=DemoResults(synthetic_rows(spec, initial_configs)),
    )
    initial_model = fit_bayesian_model(
        store,
        initial_assessment["id"],
        criterion_ids[0],
        feature_model="main-effects",
    )
    followup_sample = create_bayesian_sample(
        store,
        size=min(12, len(configs) - len(initial_configs)),
        model_ref=initial_model["id"],
        acquisition="ucb",
        exploration=1.25,
        diversity=0.25,
        seed=202,
    )
    followup_assessment = build_utility_assessment(
        store,
        sample_ref=followup_sample["id"],
        scale=7,
        rationale="none",
        criterion_refs=criterion_ids,
    )
    followup_ids = set(followup_assessment["configuration_ids"])
    followup_configs = [config for config in configs if config["id"] in followup_ids]
    analyze_utility_results(
        store,
        followup_assessment["id"],
        results=DemoResults(synthetic_rows(spec, followup_configs)),
    )
    refitted_model = fit_bayesian_model(
        store,
        [initial_assessment["id"], followup_assessment["id"]],
        criterion_ids[0],
        feature_model="main-effects",
    )

    assessment = build_utility_assessment(
        store,
        all_configs=True,
        scale=7,
        rationale="none",
        batch_size=50,
        criterion_refs=criterion_ids,
    )
    analysis = analyze_utility_results(store, assessment["id"], results=DemoResults(synthetic_rows(spec, configs)))

    output_dir = store.workspace_path / "writeup"
    plot_cca(store, output_dir / "cca.svg", mode="assessment", cell_size=0.38)
    pareto_outputs = []
    for x_criterion, y_criterion in spec["pareto"]:
        filename = f"pareto-{x_criterion}-{y_criterion}.svg"
        pareto_outputs.append(plot_pareto(store, assessment["id"], x_criterion, y_criterion, output_dir / filename))
    portfolio = select_frontier_portfolio(store, assessment["id"], criterion_ids, size=8)
    portfolio_path = output_dir / "portfolio.json"
    write_json(portfolio_path, portfolio)
    adaptive_path = output_dir / "adaptive-summary.json"
    write_json(
        adaptive_path,
        {
            "initial_sample": initial_sample["id"],
            "initial_assessment": initial_assessment["id"],
            "initial_model": initial_model["id"],
            "followup_sample": followup_sample["id"],
            "followup_assessment": followup_assessment["id"],
            "refitted_model": refitted_model["id"],
            "initial_tradeoffs": initial_sample["tradeoffs"],
            "model_tradeoffs": initial_model["tradeoffs"],
            "acquisition_tradeoffs": followup_sample["tradeoffs"],
            "followup_diagnostics": followup_sample["diagnostics"],
        },
    )
    summary = {
        "example": name,
        "project": str(store.workspace_path),
        "feasible_configurations": len(configs),
        "digital_twins": len(spec["twins"]),
        "criteria": criterion_ids,
        "assessment": assessment["id"],
        "analysis": analysis["path"],
        "cca_plot": str(output_dir / "cca.svg"),
        "pareto_plots": [item["path"] for item in pareto_outputs],
        "portfolio": str(portfolio_path),
        "adaptive_summary": str(adaptive_path),
    }
    write_json(output_dir / "demo-summary.json", summary)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate complete Zwicky demonstration projects.")
    parser.add_argument("--example", choices=["all", *DEMOS], default="all")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    names = list(DEMOS) if args.example == "all" else [args.example]
    summaries = [run_demo(name, args.output.resolve()) for name in names]
    print("\n".join(f'{item["example"]}: {item["project"]}' for item in summaries))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
