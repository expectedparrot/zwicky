from __future__ import annotations

import hashlib
import itertools
import json
import math
import random
from pathlib import Path
from typing import Any

import numpy as np

from .core import (
    Store,
    ZwickyError,
    coverage_diagnostics,
    implicit_feasible_candidates,
    read_json,
    read_jsonl,
    utility_assessment_dir,
    utility_ranking,
    write_json,
    write_jsonl,
)


FEATURE_MODELS = {"main-effects", "main-plus-pairwise"}
ACQUISITIONS = {"thompson", "ucb", "uncertainty"}


def feature_schema(dimensions: list[dict[str, Any]], feature_model: str) -> list[dict[str, Any]]:
    if feature_model not in FEATURE_MODELS:
        raise ZwickyError(f"Unknown feature model; expected one of {sorted(FEATURE_MODELS)}")
    features: list[dict[str, Any]] = [{"name": "intercept", "values": []}]
    for dimension in dimensions:
        for value in dimension["values"]:
            features.append({"name": value["id"], "values": [value["id"]]})
    if feature_model == "main-plus-pairwise":
        for left_index, left_dimension in enumerate(dimensions):
            for right_dimension in dimensions[left_index + 1 :]:
                for left_value in left_dimension["values"]:
                    for right_value in right_dimension["values"]:
                        values = sorted([left_value["id"], right_value["id"]])
                        features.append({"name": " × ".join(values), "values": values})
    return features


def feature_matrix(configs: list[dict[str, Any]], schema: list[dict[str, Any]]) -> np.ndarray:
    matrix = np.zeros((len(configs), len(schema)), dtype=float)
    if configs:
        matrix[:, 0] = 1.0
    for row_index, config in enumerate(configs):
        selected = set(config["values"])
        for column_index, feature in enumerate(schema[1:], start=1):
            if set(feature["values"]).issubset(selected):
                matrix[row_index, column_index] = 1.0
    return matrix


def model_sample_id(payload: dict[str, Any], prefix: str = "sample") -> str:
    digest = hashlib.sha1(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    return f"{prefix}-{digest[:8]}"


def save_model_sample(
    store: Store,
    method: str,
    size: int,
    candidates: list[dict[str, Any]],
    selected: list[dict[str, Any]],
    metadata: dict[str, Any],
) -> dict[str, Any]:
    selected = sorted(selected, key=lambda config: config["id"])
    diagnostics = coverage_diagnostics(store.dimensions(), candidates, selected)
    diagnostics.update(
        {
            "requested_size": size,
            "actual_size": len(selected),
            "candidate_count": len(candidates),
        }
    )
    diagnostics.update(metadata.pop("diagnostics", {}))
    payload = {
        "method": method,
        "size": size,
        "config_ids": [config["id"] for config in selected],
        **metadata,
    }
    sample = {
        "id": model_sample_id(payload),
        "method": method,
        "size": len(selected),
        "requested_size": size,
        "seed": metadata.get("seed"),
        "strength": None,
        "candidate_source": {
            "kind": "implicit-uniform-pool",
            "candidate_count": len(candidates),
            "theoretical_count": diagnostics.get("theoretical_count"),
        },
        "diagnostics": diagnostics,
        "configurations": [
            {"id": config["id"], "values": config["values"], "tensions": config.get("tensions", [])}
            for config in selected
        ],
        **metadata,
    }
    samples = store.samples()
    existing = next((item for item in samples if item["id"] == sample["id"]), None)
    if existing:
        return existing
    samples.append(sample)
    store.save_samples(samples)
    return sample


def create_d_optimal_sample(
    store: Store,
    size: int,
    feature_model: str = "main-effects",
    seed: int | None = None,
    prior_precision: float = 1.0,
    candidate_pool: int | None = None,
    max_attempts: int | None = None,
) -> dict[str, Any]:
    if size < 1:
        raise ZwickyError("Sample size must be positive")
    if prior_precision <= 0:
        raise ZwickyError("Prior precision must be positive")
    pool_size = candidate_pool or max(2_000, size * 50)
    if pool_size < size:
        raise ZwickyError("candidate-pool must be at least the requested sample size")
    candidates, pool_diagnostics = implicit_feasible_candidates(
        store, pool_size, random.Random(seed), max_attempts=max_attempts
    )
    if not candidates:
        raise ZwickyError("No feasible configurations available to sample")
    schema = feature_schema(store.dimensions(), feature_model)
    matrix = feature_matrix(candidates, schema)
    rng = np.random.default_rng(seed)
    order = rng.permutation(len(candidates))
    matrix = matrix[order]
    ordered_candidates = [candidates[index] for index in order]
    inverse = np.eye(matrix.shape[1]) / prior_precision
    selected_indices: list[int] = []
    available = np.ones(len(ordered_candidates), dtype=bool)
    log_gain = 0.0
    for _ in range(min(size, len(ordered_candidates))):
        projected = matrix @ inverse
        gains = np.einsum("ij,ij->i", projected, matrix)
        gains[~available] = -np.inf
        chosen = int(np.argmax(gains))
        chosen_gain = max(0.0, float(gains[chosen]))
        vector = matrix[chosen]
        inverse_vector = inverse @ vector
        inverse -= np.outer(inverse_vector, inverse_vector) / (1.0 + chosen_gain)
        log_gain += math.log1p(chosen_gain)
        selected_indices.append(chosen)
        available[chosen] = False

    selected = [ordered_candidates[index] for index in selected_indices]
    selected_matrix = matrix[selected_indices]
    rank = int(np.linalg.matrix_rank(selected_matrix))
    feature_count = len(schema)
    ratio = len(selected) / feature_count
    warnings = []
    if len(selected) < feature_count:
        warnings.append("The sample has fewer rows than nominal features; the prior/regularization will materially influence fitted coefficients.")
    if feature_model == "main-plus-pairwise" and ratio < 2:
        warnings.append("Pairwise interactions are weakly supported at this sample size; use a larger batch or main-effects model for greater stability.")
    return save_model_sample(
        store,
        "d-optimal",
        size,
        candidates,
        selected,
        {
            "seed": seed,
            "feature_model": feature_model,
            "prior_precision": prior_precision,
            "tradeoffs": {
                "information_vs_coverage": "D-optimality prioritizes estimability and may cover value pairs less evenly than coverage sampling.",
                "complexity_vs_sample_size": f"{feature_count} nominal features for {len(selected)} selected configurations ({ratio:.2f} rows per feature).",
                "regularization": "Prior precision stabilizes collinear categorical features but shrinks estimates toward zero.",
                "warnings": warnings,
            },
            "diagnostics": {
                **pool_diagnostics,
                "feature_count": feature_count,
                "estimable_rank": rank,
                "rows_per_feature": round(ratio, 4),
                "regularized_log_determinant_gain": round(log_gain, 4),
            },
        },
    )


def model_dir(store: Store, model_id: str) -> Path:
    return store.root / "models" / model_id


def model_manifests(store: Store) -> list[dict[str, Any]]:
    root = store.root / "models"
    if not root.exists():
        return []
    return [read_json(path, {}) for path in sorted(root.glob("*/manifest.json"))]


def find_model(store: Store, model_ref: str) -> dict[str, Any]:
    path = model_dir(store, model_ref) / "manifest.json"
    if not path.exists():
        raise ZwickyError(f"Unknown model: {model_ref}")
    return read_json(path, {})


def fit_bayesian_model(
    store: Store,
    assessment_ref: str | list[str],
    criterion_ref: str,
    feature_model: str = "main-effects",
    prior_precision: float = 1.0,
    prediction_pool: int = 10_000,
    max_attempts: int | None = None,
) -> dict[str, Any]:
    if prior_precision <= 0:
        raise ZwickyError("Prior precision must be positive")
    assessment_refs = assessment_ref if isinstance(assessment_ref, list) else [assessment_ref]
    if not assessment_refs:
        raise ZwickyError("Provide at least one utility assessment")
    assessment_rankings = [utility_ranking(store, ref) for ref in assessment_refs]
    assessment = assessment_rankings[0][0]
    criteria = assessment.get("criteria", [])
    criterion_id = criterion_ref.lower().replace("-", "_").replace(" ", "_")
    matches = [item for item in criteria if item["id"] == criterion_id or item["name"] == criterion_ref]
    if len(matches) != 1:
        raise ZwickyError(f"Criterion not found in assessment: {criterion_ref}")
    criterion = matches[0]
    pooled_scores: dict[str, list[float]] = {}
    for other_assessment, ranking in assessment_rankings:
        other_criteria = {item["id"] for item in other_assessment.get("criteria", [])}
        if criterion["id"] not in other_criteria:
            raise ZwickyError(
                f"Criterion {criterion['id']} is missing from assessment {other_assessment['id']}"
            )
        for row in ranking:
            score = row.get("criterion_means", {}).get(criterion["id"])
            if score is not None:
                pooled_scores.setdefault(row["config_id"], []).append(float(score))
    if len(pooled_scores) < 2:
        raise ZwickyError("At least two scored configurations are required to fit a model")
    ranked_rows: dict[str, dict[str, Any]] = {}
    for _, ranking in assessment_rankings:
        for row in ranking:
            if row.get("value_ids"):
                ranked_rows[row["config_id"]] = row
    training_configs = [
        {"id": config_id, "values": ranked_rows[config_id]["value_ids"], "tensions": []}
        for config_id in pooled_scores
        if config_id in ranked_rows
    ]
    if len(training_configs) < 2:
        raise ZwickyError(
            "Fitted assessments do not contain configuration value IDs; re-analyze them with the current Zwicky version"
        )
    targets = np.array(
        [sum(pooled_scores[config["id"]]) / len(pooled_scores[config["id"]]) for config in training_configs]
    )
    schema = feature_schema(store.dimensions(), feature_model)
    matrix = feature_matrix(training_configs, schema)

    ridge_precision = prior_precision * np.eye(matrix.shape[1])
    initial_covariance = np.linalg.pinv(ridge_precision + matrix.T @ matrix)
    initial_mean = initial_covariance @ matrix.T @ targets
    residuals = targets - matrix @ initial_mean
    noise_variance = max(float(np.mean(residuals**2)), 0.05)
    posterior_precision = ridge_precision + matrix.T @ matrix / noise_variance
    covariance = np.linalg.pinv(posterior_precision)
    posterior_mean = covariance @ matrix.T @ targets / noise_variance
    fitted = matrix @ posterior_mean
    rmse = float(np.sqrt(np.mean((targets - fitted) ** 2)))
    target_variance = float(np.var(targets))
    r_squared = 1 - float(np.mean((targets - fitted) ** 2)) / target_variance if target_variance > 0 else None

    payload = {
        "assessments": [item[0]["id"] for item in assessment_rankings],
        "criterion": criterion["id"],
        "feature_model": feature_model,
        "prior_precision": prior_precision,
        "training_ids": [config["id"] for config in training_configs],
    }
    model_id = model_sample_id(payload, prefix="model")
    destination = model_dir(store, model_id)
    destination.mkdir(parents=True, exist_ok=True)

    if prediction_pool < 1:
        raise ZwickyError("prediction-pool must be positive")
    all_configs, prediction_diagnostics = implicit_feasible_candidates(
        store,
        prediction_pool,
        random.Random(0),
        max_attempts=max_attempts,
    )
    all_matrix = feature_matrix(all_configs, schema)
    predictions = all_matrix @ posterior_mean
    epistemic_variances = np.einsum("ij,jk,ik->i", all_matrix, covariance, all_matrix)
    prediction_rows = [
        {
            "config_id": config["id"],
            "mean": round(float(mean), 6),
            "epistemic_std": round(float(math.sqrt(max(0, variance))), 6),
            "predictive_std": round(float(math.sqrt(max(0, variance) + noise_variance)), 6),
            "observed": config["id"] in payload["training_ids"],
        }
        for config, mean, variance in zip(all_configs, predictions, epistemic_variances)
    ]
    prediction_path = destination / "predictions.jsonl"
    write_jsonl(prediction_path, prediction_rows)
    parameter_path = destination / "posterior.json"
    write_json(
        parameter_path,
        {
            "feature_schema": schema,
            "mean": posterior_mean.tolist(),
            "covariance": covariance.tolist(),
            "noise_variance": noise_variance,
        },
    )
    feature_count = len(schema)
    ratio = len(training_configs) / feature_count
    warnings = []
    if ratio < 1:
        warnings.append("There are fewer observations than nominal features; posterior estimates depend strongly on the prior.")
    if r_squared is not None and r_squared < 0.25:
        warnings.append("In-sample fit is weak; acquisition should emphasize uncertainty or use a richer feature model.")
    manifest = {
        "id": model_id,
        "type": "bayesian-linear",
        "assessments": payload["assessments"],
        "assessment": payload["assessments"][0],
        "criterion": criterion,
        "feature_model": feature_model,
        "prior_precision": prior_precision,
        "training_configurations": len(training_configs),
        "pooled_score_count": sum(len(scores) for scores in pooled_scores.values()),
        "training_ids": payload["training_ids"],
        "feature_count": feature_count,
        "posterior": str(parameter_path),
        "predictions": str(prediction_path),
        "prediction_pool": len(all_configs),
        "prediction_pool_diagnostics": prediction_diagnostics,
        "diagnostics": {
            "rmse": round(rmse, 6),
            "r_squared": round(r_squared, 6) if r_squared is not None else None,
            "noise_variance": round(noise_variance, 6),
            "rows_per_feature": round(ratio, 4),
        },
        "tradeoffs": {
            "interpretability_vs_flexibility": f"The {feature_model} surrogate captures only the encoded low-order categorical structure.",
            "prior_influence": f"Prior precision is {prior_precision}; higher values shrink effects more strongly and reduce posterior variance.",
            "fit_vs_uncertainty": "Training fit describes interpolation of scored configurations; posterior uncertainty drives exploration of unscored regions.",
            "warnings": warnings,
        },
    }
    write_json(destination / "manifest.json", manifest)
    return manifest


def morphological_distance(left: dict[str, Any], right: dict[str, Any]) -> int:
    return len(set(left["values"]) ^ set(right["values"])) // 2


def create_bayesian_sample(
    store: Store,
    size: int,
    model_ref: str,
    acquisition: str = "thompson",
    exploration: float = 1.0,
    diversity: float = 0.2,
    seed: int | None = None,
    candidate_pool: int | None = None,
    max_attempts: int | None = None,
) -> dict[str, Any]:
    if size < 1:
        raise ZwickyError("Sample size must be positive")
    if acquisition not in ACQUISITIONS:
        raise ZwickyError(f"Unknown acquisition; expected one of {sorted(ACQUISITIONS)}")
    if exploration < 0 or diversity < 0:
        raise ZwickyError("Exploration and diversity must be non-negative")
    manifest = find_model(store, model_ref)
    posterior = read_json(Path(manifest["posterior"]), {})
    schema = posterior["feature_schema"]
    mean = np.array(posterior["mean"], dtype=float)
    covariance = np.array(posterior["covariance"], dtype=float)
    observed = set(manifest["training_ids"])
    pool_size = candidate_pool or max(2_000, size * 50)
    if pool_size < size:
        raise ZwickyError("candidate-pool must be at least the requested sample size")
    candidates, pool_diagnostics = implicit_feasible_candidates(
        store,
        pool_size,
        random.Random(seed),
        max_attempts=max_attempts,
        exclude_ids=observed,
    )
    if not candidates:
        raise ZwickyError("No unscored feasible configurations remain")
    matrix = feature_matrix(candidates, schema)
    predicted_mean = matrix @ mean
    epistemic_std = np.sqrt(np.maximum(0, np.einsum("ij,jk,ik->i", matrix, covariance, matrix)))
    direction = manifest["criterion"]["direction"]
    orientation = 1.0 if direction == "maximize" else -1.0
    rng = np.random.default_rng(seed)
    if acquisition == "thompson":
        draw = rng.multivariate_normal(mean, covariance, check_valid="ignore")
        base_scores = orientation * (matrix @ draw)
        acquisition_note = "A posterior draw balances exploration and exploitation implicitly; batches vary with the seed."
    elif acquisition == "ucb":
        base_scores = orientation * predicted_mean + exploration * epistemic_std
        acquisition_note = "UCB adds an explicit uncertainty bonus; larger exploration values favor less-known configurations."
    else:
        base_scores = epistemic_std
        acquisition_note = "Uncertainty sampling ignores predicted utility and targets information gain only."

    score_min, score_max = float(np.min(base_scores)), float(np.max(base_scores))
    normalized = (base_scores - score_min) / (score_max - score_min) if score_max > score_min else np.zeros_like(base_scores)
    selected_indices: list[int] = []
    remaining = set(range(len(candidates)))
    adjusted_at_selection: list[float] = []
    while remaining and len(selected_indices) < size:
        best_index = None
        best_score = -math.inf
        for index in remaining:
            diversity_score = 0.0
            if selected_indices:
                max_dimensions = max(1, len(store.dimensions()))
                diversity_score = min(
                    morphological_distance(candidates[index], candidates[chosen]) for chosen in selected_indices
                ) / max_dimensions
            adjusted = float(normalized[index]) + diversity * diversity_score
            if adjusted > best_score:
                best_index, best_score = index, adjusted
        assert best_index is not None
        selected_indices.append(best_index)
        adjusted_at_selection.append(best_score)
        remaining.remove(best_index)

    selected = [candidates[index] for index in selected_indices]
    selected_means = [float(predicted_mean[index]) for index in selected_indices]
    selected_stds = [float(epistemic_std[index]) for index in selected_indices]
    best_predicted_indices = np.argsort(orientation * predicted_mean)[::-1][: len(selected_indices)]
    best_predicted_mean = float(np.mean(predicted_mean[best_predicted_indices])) if len(best_predicted_indices) else None
    selected_mean = float(np.mean(selected_means)) if selected_means else None
    exploitation_cost = orientation * (best_predicted_mean - selected_mean) if best_predicted_mean is not None else None
    return save_model_sample(
        store,
        "bayesian",
        size,
        candidates,
        selected,
        {
            "seed": seed,
            "model_id": manifest["id"],
            "criterion": manifest["criterion"],
            "acquisition": acquisition,
            "exploration": exploration,
            "diversity": diversity,
            "tradeoffs": {
                "acquisition": acquisition_note,
                "exploration_vs_exploitation": f"Exploration={exploration}; estimated mean-score concession versus pure predicted-best selection is {exploitation_cost:.4f}." if exploitation_cost is not None else acquisition_note,
                "quality_vs_diversity": f"Diversity bonus={diversity}; larger values spread the batch across more morphological choices but can lower immediate predicted utility.",
                "model_risk": manifest["tradeoffs"],
            },
            "diagnostics": {
                **pool_diagnostics,
                "unscored_candidates": len(candidates),
                "selected_predicted_mean": round(float(np.mean(selected_means)), 6),
                "selected_mean_epistemic_std": round(float(np.mean(selected_stds)), 6),
                "candidate_mean_epistemic_std": round(float(np.mean(epistemic_std)), 6),
                "estimated_exploitation_cost": round(float(exploitation_cost), 6) if exploitation_cost is not None else None,
                "mean_adjusted_acquisition": round(float(np.mean(adjusted_at_selection)), 6),
            },
        },
    )
