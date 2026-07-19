from __future__ import annotations

import hashlib
import json
import math
import random
import statistics
from pathlib import Path
from typing import Any

from .core import (
    Store,
    ZwickyError,
    config_description,
    find_utility_assessment,
    pareto_frontier,
    select_frontier_portfolio,
    selected_configurations,
    slugify,
    utility_assessment_dir,
    utility_ranking,
    value_name_map,
    write_json,
)


def _artifact_id(prefix: str, payload: dict[str, Any]) -> str:
    digest = hashlib.sha1(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return f"{prefix}-{digest[:8]}"


def _save_artifact(
    store: Store,
    assessment_id: str,
    filename: str,
    artifact: dict[str, Any],
    output: str | Path | None = None,
) -> dict[str, Any]:
    decision_dir = utility_assessment_dir(store, assessment_id) / "decision"
    decision_dir.mkdir(parents=True, exist_ok=True)
    path = decision_dir / filename
    artifact = {**artifact, "artifact": str(path)}
    write_json(path, artifact)
    if output is not None:
        export_path = Path(output).expanduser()
        if not export_path.is_absolute():
            export_path = Path.cwd() / export_path
        export_path.parent.mkdir(parents=True, exist_ok=True)
        write_json(export_path, artifact)
        artifact["export"] = str(export_path)
    return artifact


def _selected_configs(store: Store, manifest: dict[str, Any]) -> list[dict[str, Any]]:
    source = manifest.get("source")
    return selected_configurations(
        store,
        source if source != "all-configs" else None,
        source == "all-configs",
    )[1]


def utility_preview(
    store: Store,
    assessment_ref: str,
    examples: int = 2,
    output: str | Path | None = None,
) -> dict[str, Any]:
    if examples < 1:
        raise ZwickyError("Preview examples must be positive")
    manifest = find_utility_assessment(store, assessment_ref)
    configs = _selected_configs(store, manifest)
    labels = value_name_map(store.dimensions())
    try:
        from edsl import AgentList

        agents = list(AgentList.git.load(manifest["agent_list"]))
    except Exception as exc:
        raise ZwickyError(f"Could not load assessment AgentList: {exc}") from exc
    resolved = manifest.get("prompt_settings", {}).get("resolved_criteria", [])
    if not resolved:
        resolved = [
            {
                "criterion_id": criterion["id"],
                "question": criterion["question"],
                "rationale_question": None,
                "low_label": "very low",
                "high_label": "very high",
            }
            for criterion in manifest.get("criteria", [])
        ]
    interviews = []
    preview_panels = []
    if manifest.get("panels"):
        for panel in manifest["panels"]:
            try:
                panel_agents = list(AgentList.git.load(panel["agent_list"]))
            except Exception as exc:
                raise ZwickyError(f"Could not load evaluator panel AgentList: {exc}") from exc
            panel_criteria = set(panel["criteria"])
            preview_panels.append(
                (panel_agents[0], [item for item in resolved if item["criterion_id"] in panel_criteria])
            )
    else:
        preview_panels = [(agents[0], resolved)]
    pairs = [
        (agent, panel_prompts, cfg)
        for cfg in configs[:examples]
        for agent, panel_prompts in preview_panels
    ]
    for agent, panel_prompts, cfg in pairs[:examples]:
        description = config_description(cfg, labels)
        interviews.append(
            {
                "agent_name": agent.name,
                "agent_traits": dict(agent.traits),
                "agent_instruction": agent.instruction,
                "config_id": cfg["id"],
                "config_description": description,
                "questions": [
                    {
                        **prompt,
                        "rendered_question": f'{prompt["question"]}\n\n{description}',
                        "rendered_rationale_question": (
                            f'{prompt["rationale_question"]}\n\n{description}'
                            if prompt.get("rationale_question")
                            else None
                        ),
                        "scale": list(range(1, manifest.get("scale", 7) + 1)),
                    }
                    for prompt in panel_prompts
                ],
            }
        )
    expected_jobs = manifest.get("expected_jobs", len(agents) * len(configs))
    artifact = {
        "type": "utility-preview",
        "assessment": manifest["id"],
        "source": manifest.get("source"),
        "agents": len(agents),
        "configurations": len(configs),
        "criteria": manifest.get("criteria", []),
        "questions_per_interview": manifest.get("questions"),
        "expected_interviews": expected_jobs,
        "expected_numeric_scores": manifest.get("expected_scores", expected_jobs),
        "evaluator_panels": manifest.get("panels", []),
        "shards": manifest.get("shards", 1),
        "run_commands": manifest.get("run_commands", []),
        "prompt_settings": manifest.get("prompt_settings", {}),
        "model_and_cost": "Selected by EDSL at execution time; inspect the Jobs package before running.",
        "examples": interviews,
    }
    return _save_artifact(store, manifest["id"], "preview.json", artifact, output)


def _criterion_lookup(manifest: dict[str, Any], refs: list[str] | None = None) -> list[dict[str, Any]]:
    criteria = manifest.get("criteria", [])
    if not refs:
        return criteria
    selected = []
    for ref in refs:
        ref_id = slugify(ref).replace("-", "_")
        matches = [row for row in criteria if row["id"] == ref_id or row["name"] == ref]
        if len(matches) != 1:
            raise ZwickyError(f"Criterion not found in assessment: {ref}")
        selected.append(matches[0])
    return selected


def _stakeholder_scores(row: dict[str, Any]) -> dict[str, dict[str, float]]:
    grouped: dict[str, dict[str, list[float]]] = {}
    for item in row.get("by_stakeholder", []):
        grouped.setdefault(item["stakeholder"], {}).setdefault(item["criterion_id"], []).append(
            float(item["score"])
        )
    return {
        stakeholder: {
            criterion: round(sum(scores) / len(scores), 4)
            for criterion, scores in criterion_scores.items()
        }
        for stakeholder, criterion_scores in grouped.items()
    }


def compare_configurations(
    store: Store,
    assessment_ref: str,
    config_refs: list[str],
    output: str | Path | None = None,
) -> dict[str, Any]:
    if len(config_refs) < 2:
        raise ZwickyError("Compare at least two configurations")
    manifest, ranking = utility_ranking(store, assessment_ref)
    by_id = {row["config_id"]: row for row in ranking}
    missing = [ref for ref in config_refs if ref not in by_id]
    if missing:
        raise ZwickyError(f"Configurations not found in assessment: {', '.join(missing)}")
    rows = [by_id[ref] for ref in config_refs]
    dimensions = store.dimensions()
    value_info = {
        value["id"]: {"dimension_id": dim["id"], "dimension": dim["name"], "value": value["name"]}
        for dim in dimensions
        for value in dim["values"]
    }
    all_criteria = manifest.get("criteria", [])
    frontier_ids: set[str] = set()
    if len(all_criteria) >= 2:
        frontier = pareto_frontier(store, assessment_ref, [row["id"] for row in all_criteria])
        frontier_ids = {row["config_id"] for row in frontier["points"] if row["frontier"]}
    cards = []
    for row in rows:
        selections = {
            value_info[value_id]["dimension"]: value_info[value_id]["value"]
            for value_id in row.get("value_ids", [])
            if value_id in value_info
        }
        cards.append(
            {
                "config_id": row["config_id"],
                "selections": selections,
                "criterion_means": row.get("criterion_means", {}),
                "composite": row.get("mean_score"),
                "pareto_frontier": row["config_id"] in frontier_ids if frontier_ids else None,
                "stakeholder_scores": _stakeholder_scores(row),
                "rationales": row.get("rationales", []),
            }
        )
    differing_dimensions = []
    for dim in dimensions:
        values = {
            next(
                (value_info[value_id]["value"] for value_id in row.get("value_ids", []) if value_info.get(value_id, {}).get("dimension_id") == dim["id"]),
                None,
            )
            for row in rows
        }
        if len(values) > 1:
            differing_dimensions.append(dim["name"])
    payload = {"assessment": manifest["id"], "configs": config_refs}
    artifact = {
        "id": _artifact_id("comparison", payload),
        "type": "configuration-comparison",
        "assessment": manifest["id"],
        "criteria": all_criteria,
        "differing_dimensions": differing_dimensions,
        "configurations": cards,
    }
    return _save_artifact(store, manifest["id"], f'{artifact["id"]}.json', artifact, output)


def disagreement_analysis(
    store: Store,
    assessment_ref: str,
    limit: int = 20,
    output: str | Path | None = None,
) -> dict[str, Any]:
    if limit < 1:
        raise ZwickyError("Disagreement limit must be positive")
    manifest, ranking = utility_ranking(store, assessment_ref)
    records = []
    for row in ranking:
        grouped: dict[str, dict[str, list[float]]] = {}
        for item in row.get("by_stakeholder", []):
            grouped.setdefault(item["criterion_id"], {}).setdefault(item["stakeholder"], []).append(
                float(item["score"])
            )
        for criterion_id, stakeholder_scores in grouped.items():
            segment_means = {
                name: sum(scores) / len(scores) for name, scores in stakeholder_scores.items()
            }
            all_scores = [score for scores in stakeholder_scores.values() for score in scores]
            if not all_scores:
                continue
            highest = max(segment_means, key=lambda name: (segment_means[name], name))
            lowest = min(segment_means, key=lambda name: (segment_means[name], name))
            records.append(
                {
                    "config_id": row["config_id"],
                    "values": row.get("values", []),
                    "criterion_id": criterion_id,
                    "overall_mean": round(sum(all_scores) / len(all_scores), 4),
                    "score_std": round(statistics.pstdev(all_scores), 4) if len(all_scores) > 1 else 0.0,
                    "stakeholder_range": round(segment_means[highest] - segment_means[lowest], 4),
                    "highest_stakeholder": {"name": highest, "mean": round(segment_means[highest], 4)},
                    "lowest_stakeholder": {"name": lowest, "mean": round(segment_means[lowest], 4)},
                    "stakeholder_means": {name: round(value, 4) for name, value in sorted(segment_means.items())},
                    "ratings": len(all_scores),
                }
            )
    records.sort(key=lambda row: (-row["stakeholder_range"], -row["score_std"], row["config_id"]))
    criterion_summary = []
    for criterion in manifest.get("criteria", []):
        matches = [row for row in records if row["criterion_id"] == criterion["id"]]
        criterion_summary.append(
            {
                "criterion_id": criterion["id"],
                "mean_stakeholder_range": round(sum(row["stakeholder_range"] for row in matches) / len(matches), 4) if matches else None,
                "mean_score_std": round(sum(row["score_std"] for row in matches) / len(matches), 4) if matches else None,
            }
        )
    artifact = {
        "type": "stakeholder-disagreement",
        "assessment": manifest["id"],
        "criteria": criterion_summary,
        "configurations_analyzed": len(ranking),
        "most_divisive": records[:limit],
        "all_records": records,
    }
    return _save_artifact(store, manifest["id"], "disagreement.json", artifact, output)


def weight_sensitivity(
    store: Store,
    assessment_ref: str,
    criterion_refs: list[str] | None = None,
    draws: int = 1000,
    seed: int = 123,
    output: str | Path | None = None,
) -> dict[str, Any]:
    if draws < 1 or draws > 100_000:
        raise ZwickyError("Sensitivity draws must be between 1 and 100000")
    manifest, ranking = utility_ranking(store, assessment_ref)
    criteria = _criterion_lookup(manifest, criterion_refs)
    if len(criteria) < 2:
        raise ZwickyError("Weight sensitivity requires at least two criteria")
    candidates = [
        row for row in ranking if all(c["id"] in row.get("criterion_means", {}) for c in criteria)
    ]
    if not candidates:
        raise ZwickyError("No configurations have complete scores for the selected criteria")
    scale = manifest.get("scale", 7)

    def oriented(row: dict[str, Any], criterion: dict[str, Any]) -> float:
        score = float(row["criterion_means"][criterion["id"]])
        return score if criterion["direction"] == "maximize" else scale + 1 - score

    stats = {
        row["config_id"]: {"wins": 0.0, "rank_sum": 0.0, "min_rank": len(candidates), "max_rank": 1}
        for row in candidates
    }
    rng = random.Random(seed)
    for _ in range(draws):
        raw = [rng.expovariate(1.0) for _ in criteria]
        total = sum(raw)
        weights = [value / total for value in raw]
        scored = [
            (
                sum(weight * oriented(row, criterion) for weight, criterion in zip(weights, criteria)),
                row["config_id"],
            )
            for row in candidates
        ]
        scored.sort(key=lambda item: (-item[0], item[1]))
        best = scored[0][0]
        winners = [config_id for score, config_id in scored if math.isclose(score, best, abs_tol=1e-12)]
        for winner in winners:
            stats[winner]["wins"] += 1 / len(winners)
        for rank, (_, config_id) in enumerate(scored, start=1):
            stats[config_id]["rank_sum"] += rank
            stats[config_id]["min_rank"] = min(stats[config_id]["min_rank"], rank)
            stats[config_id]["max_rank"] = max(stats[config_id]["max_rank"], rank)
    baseline_total = sum(float(c.get("weight", 1.0)) for c in criteria)
    baseline_weights = {c["id"]: float(c.get("weight", 1.0)) / baseline_total for c in criteria}
    baseline = sorted(
        candidates,
        key=lambda row: (
            -sum(baseline_weights[c["id"]] * oriented(row, c) for c in criteria),
            row["config_id"],
        ),
    )
    baseline_ranks = {row["config_id"]: rank for rank, row in enumerate(baseline, start=1)}
    results = [
        {
            "config_id": row["config_id"],
            "values": row.get("values", []),
            "baseline_rank": baseline_ranks[row["config_id"]],
            "win_share": round(stats[row["config_id"]]["wins"] / draws, 6),
            "mean_rank": round(stats[row["config_id"]]["rank_sum"] / draws, 4),
            "best_rank": stats[row["config_id"]]["min_rank"],
            "worst_rank": stats[row["config_id"]]["max_rank"],
        }
        for row in candidates
    ]
    results.sort(key=lambda row: (-row["win_share"], row["mean_rank"], row["config_id"]))
    payload = {"assessment": manifest["id"], "criteria": [c["id"] for c in criteria], "draws": draws, "seed": seed}
    artifact = {
        "id": _artifact_id("sensitivity", payload),
        "type": "weight-sensitivity",
        "assessment": manifest["id"],
        "criteria": criteria,
        "baseline_weights": baseline_weights,
        "draws": draws,
        "seed": seed,
        "method": "Uniform Dirichlet draws over nonnegative criterion weights that sum to one.",
        "configurations": results,
    }
    return _save_artifact(store, manifest["id"], f'{artifact["id"]}.json', artifact, output)


def create_shortlist(
    store: Store,
    assessment_ref: str,
    criterion_refs: list[str],
    size: int,
    output: str | Path | None = None,
) -> dict[str, Any]:
    portfolio = select_frontier_portfolio(store, assessment_ref, criterion_refs, size)
    manifest = find_utility_assessment(store, assessment_ref)
    scale = manifest.get("scale", 7)
    criteria = portfolio["criteria"]
    selected = portfolio["configurations"]

    def distance(left: dict[str, Any], right: dict[str, Any]) -> int:
        return len(set(left.get("value_ids", [])) ^ set(right.get("value_ids", []))) // 2

    explained = []
    prior: list[dict[str, Any]] = []
    for index, config in enumerate(selected, start=1):
        oriented_scores = []
        for criterion in criteria:
            raw = config["scores"][criterion["id"]]
            oriented_scores.append(
                (raw if criterion["direction"] == "maximize" else scale + 1 - raw, criterion, raw)
            )
        strongest = max(oriented_scores, key=lambda item: item[0])
        weakest = min(oriented_scores, key=lambda item: item[0])
        min_distance = min((distance(config, other) for other in prior), default=None)
        reason = (
            "Highest current composite score among the selected-criteria Pareto frontier."
            if index == 1
            else f"Adds a frontier-efficient alternative at least {min_distance} morphological dimensions from earlier selections."
        )
        explained.append(
            {
                **config,
                "shortlist_order": index,
                "why_included": reason,
                "strongest_criterion": {"id": strongest[1]["id"], "score": strongest[2]},
                "principal_tradeoff": {"id": weakest[1]["id"], "score": weakest[2]},
                "minimum_distance_to_earlier_selection": min_distance,
            }
        )
        prior.append(config)
    payload = {"assessment": assessment_ref, "criteria": criterion_refs, "size": size}
    artifact = {
        "id": _artifact_id("shortlist", payload),
        "type": "explained-shortlist",
        "assessment": portfolio["assessment"],
        "criteria": criteria,
        "requested_size": size,
        "size": len(explained),
        "frontier_count": portfolio["frontier_count"],
        "selection_method": "Highest composite frontier point followed by greedy morphological diversity.",
        "configurations": explained,
    }
    return _save_artifact(store, portfolio["assessment"], f'{artifact["id"]}.json', artifact, output)
