from __future__ import annotations

import hashlib
import json
import math
import random
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from typing import Any

import numpy as np

from .core import (
    DEFAULT_UTILITY_AGENT_INSTRUCTION,
    Store,
    ZwickyError,
    copy_ep_artifact,
    read_json,
    result_value,
    selected_configurations,
    stakeholder_agent_list,
    value_name_map,
    write_json,
    write_jsonl,
)
from .modeling import feature_matrix, feature_schema


HUMANIZE_CHOICE_CSS = """.edsl-question-text { white-space: normal !important; }
table { display: inline-table; width: calc(50% - 16px); box-sizing: border-box; border-collapse: separate; border-spacing: 0; vertical-align: top; margin: 1.25rem 0 1.5rem; table-layout: fixed; border: 2px solid #b9cdbf; border-radius: 14px; overflow: hidden; background: #fbfcfb; }
table + table { margin-left: 24px; }
table th, table td { text-align: left; vertical-align: top; background: #fbfcfb; border: 0; }
table th { color: #24543b; font-size: 1.35rem; padding: 1.5rem 2rem .75rem; }
table td { font-size: 1.1rem; line-height: 1.5; padding: .25rem 2rem; }
table tbody tr:last-child td { position: relative; padding-top: 1.5rem; padding-bottom: 1.5rem; font-size: 1.4rem; font-weight: 700; }
table tbody tr:last-child td::before { content: ''; position: absolute; top: .65rem; left: 2rem; right: 2rem; border-top: 1px solid #ddd; }
input[type='radio'] { accent-color: #24543b; }
@media (max-width: 700px) { table { display: table; width: 100%; margin: .75rem 0; } table + table { margin-left: 0; } table th { padding: 1.1rem 1.25rem .6rem; } table td { padding-left: 1.25rem; padding-right: 1.25rem; font-size: .95rem; } table tbody tr:last-child td::before { left: 1.25rem; right: 1.25rem; } }"""


def _stable_id(prefix: str, payload: dict[str, Any]) -> str:
    digest = hashlib.sha1(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return f"{prefix}-{digest[:8]}"


def preference_root(store: Store) -> Path:
    return store.root / "preference"


def _design_path(store: Store, design_id: str) -> Path:
    return preference_root(store) / "designs" / design_id / "design.json"


def _assessment_path(store: Store, assessment_id: str) -> Path:
    return preference_root(store) / "assessments" / assessment_id


def _model_path(store: Store, model_id: str) -> Path:
    return preference_root(store) / "models" / model_id


def find_preference_design(store: Store, design_id: str) -> dict[str, Any]:
    path = _design_path(store, design_id)
    if not path.exists():
        raise ZwickyError(f"Unknown preference design: {design_id}")
    return read_json(path, {})


def find_preference_assessment(store: Store, assessment_id: str) -> dict[str, Any]:
    path = _assessment_path(store, assessment_id) / "manifest.json"
    if not path.exists():
        raise ZwickyError(f"Unknown preference assessment: {assessment_id}")
    return read_json(path, {})


def find_preference_model(store: Store, model_id: str) -> dict[str, Any]:
    path = _model_path(store, model_id) / "manifest.json"
    if not path.exists():
        raise ZwickyError(f"Unknown preference model: {model_id}")
    return read_json(path, {})


def _resolve_evaluators(store: Store, refs: list[str] | None) -> list[dict[str, Any]]:
    stakeholders = store.stakeholders()
    if not stakeholders:
        raise ZwickyError("Add at least one evaluator stakeholder before designing comparisons")
    if not refs:
        return stakeholders
    selected = []
    for ref in refs:
        matches = [
            item for item in stakeholders
            if item["id"] == ref or item["name"] == ref
        ]
        if len(matches) != 1:
            raise ZwickyError(f"Unknown evaluator stakeholder: {ref}")
        item = matches[0]
        if item["id"] not in {row["id"] for row in selected}:
            selected.append(item)
    return selected


def _pair_key(left_id: str, right_id: str, left_price: float, right_price: float) -> str:
    return "|".join(
        [left_id, right_id, f"{left_price:.6g}", f"{right_price:.6g}"]
    )


def _candidate_pairs(
    configs: list[dict[str, Any]],
    prices: list[float],
    count: int,
    rng: random.Random,
) -> list[dict[str, Any]]:
    if len(configs) < 2:
        raise ZwickyError("A preference design requires at least two configurations")
    seen = set()
    candidates = []
    attempts = 0
    limit = max(count * 20, 2_000)
    while len(candidates) < count and attempts < limit:
        attempts += 1
        left, right = rng.sample(configs, 2)
        left_price = float(rng.choice(prices))
        right_price = float(rng.choice(prices))
        key = _pair_key(left["id"], right["id"], left_price, right_price)
        reverse = _pair_key(right["id"], left["id"], right_price, left_price)
        if key in seen or reverse in seen:
            continue
        seen.add(key)
        candidates.append(
            {
                "left": left,
                "right": right,
                "left_price": left_price,
                "right_price": right_price,
            }
        )
    return candidates


def _balanced_select(candidates: list[dict[str, Any]], size: int) -> list[dict[str, Any]]:
    selected = []
    config_counts: dict[str, int] = {}
    value_counts: dict[str, int] = {}
    price_counts: dict[float, int] = {}
    remaining = list(candidates)
    while remaining and len(selected) < size:
        def score(pair: dict[str, Any]) -> tuple[float, str]:
            config_gain = sum(1 / (1 + config_counts.get(side["id"], 0)) for side in (pair["left"], pair["right"]))
            value_gain = sum(
                1 / (1 + value_counts.get(value, 0))
                for side in (pair["left"], pair["right"])
                for value in side["values"]
            )
            price_gain = sum(
                1 / (1 + price_counts.get(price, 0))
                for price in (pair["left_price"], pair["right_price"])
            )
            return config_gain + value_gain + price_gain, _pair_key(
                pair["left"]["id"], pair["right"]["id"], pair["left_price"], pair["right_price"]
            )
        chosen = max(remaining, key=score)
        remaining.remove(chosen)
        selected.append(chosen)
        for side in (chosen["left"], chosen["right"]):
            config_counts[side["id"]] = config_counts.get(side["id"], 0) + 1
            for value in side["values"]:
                value_counts[value] = value_counts.get(value, 0) + 1
        for price in (chosen["left_price"], chosen["right_price"]):
            price_counts[price] = price_counts.get(price, 0) + 1
    return selected


def _adaptive_select(
    store: Store,
    candidates: list[dict[str, Any]],
    size: int,
    model: dict[str, Any],
) -> list[dict[str, Any]]:
    posterior = read_json(Path(model["posterior"]), {})
    schema = posterior["feature_schema"]
    mean = np.asarray(posterior["mean"], dtype=float)
    covariance = np.asarray(posterior["covariance"], dtype=float)
    rows = []
    for pair in candidates:
        left_x = feature_matrix([pair["left"]], schema)[0]
        right_x = feature_matrix([pair["right"]], schema)[0]
        left = np.concatenate([left_x, [pair["left_price"]]])
        right = np.concatenate([right_x, [pair["right_price"]]])
        diff = left - right
        delta = float(diff @ mean)
        probability = 1 / (1 + math.exp(-max(-30, min(30, delta))))
        variance = float(diff @ covariance @ diff)
        information = probability * (1 - probability) * max(variance, 0)
        rows.append((information, pair))
    rows.sort(
        key=lambda item: (
            -item[0],
            _pair_key(item[1]["left"]["id"], item[1]["right"]["id"], item[1]["left_price"], item[1]["right_price"]),
        )
    )
    return [pair for _, pair in rows[:size]]


def create_preference_design(
    store: Store,
    pairs: int,
    prices: list[float],
    sample_ref: str | None = None,
    all_configs: bool = False,
    design: str = "balanced",
    evaluator_refs: list[str] | None = None,
    outside_option: bool = True,
    seed: int | None = None,
    candidate_pool: int | None = None,
    model_ref: str | None = None,
) -> dict[str, Any]:
    if pairs < 1:
        raise ZwickyError("pairs must be positive")
    if design not in {"balanced", "adaptive"}:
        raise ZwickyError("design must be balanced or adaptive")
    if not prices or any(price <= 0 for price in prices):
        raise ZwickyError("price-levels must contain positive numbers")
    if design == "adaptive" and not model_ref:
        raise ZwickyError("adaptive preference design requires --model")
    source, configs = selected_configurations(store, sample_ref, all_configs)
    evaluators = _resolve_evaluators(store, evaluator_refs)
    rng = random.Random(seed)
    pool_size = candidate_pool or max(2_000, pairs * 30)
    candidates = _candidate_pairs(configs, prices, pool_size, rng)
    if len(candidates) < pairs:
        raise ZwickyError(f"Only {len(candidates)} distinct comparison pairs are available")
    if design == "balanced":
        selected = _balanced_select(candidates, pairs)
        model = None
    else:
        model = find_preference_model(store, model_ref or "")
        selected = _adaptive_select(store, candidates, pairs, model)
    pair_rows = []
    for index, pair in enumerate(selected, 1):
        pair_rows.append(
            {
                "pair_id": f"pair-{index:04d}",
                "left_config_id": pair["left"]["id"],
                "left_values": pair["left"]["values"],
                "left_price": pair["left_price"],
                "right_config_id": pair["right"]["id"],
                "right_values": pair["right"]["values"],
                "right_price": pair["right_price"],
            }
        )
    payload = {
        "source": source,
        "pairs": pair_rows,
        "prices": sorted(set(prices)),
        "design": design,
        "evaluators": [item["id"] for item in evaluators],
        "outside_option": outside_option,
        "seed": seed,
        "model": model_ref,
    }
    design_id = _stable_id("preference-design", payload)
    counts: dict[str, int] = {}
    for pair in pair_rows:
        for config_id in (pair["left_config_id"], pair["right_config_id"]):
            counts[config_id] = counts.get(config_id, 0) + 1
    artifact = {
        "id": design_id,
        "type": "preference-design",
        **payload,
        "pair_count": len(pair_rows),
        "configuration_count": len(configs),
        "candidate_pair_count": len(candidates),
        "diagnostics": {
            "configurations_exercised": len(counts),
            "min_config_appearances": min(counts.values()) if counts else 0,
            "max_config_appearances": max(counts.values()) if counts else 0,
            "price_levels": sorted(set(prices)),
        },
    }
    path = _design_path(store, design_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, artifact)
    return {**artifact, "path": str(path)}


def build_preference_assessment(
    store: Store,
    design_ref: str,
    instruction: str | None = None,
    question: str | None = None,
    presentation_ref: str | None = None,
) -> dict[str, Any]:
    try:
        from edsl import Jobs, QuestionMultipleChoice, Scenario, ScenarioList, Survey
    except ImportError as exc:
        raise ZwickyError("EDSL is required to build preference assessments") from exc
    design = find_preference_design(store, design_ref)
    evaluators = _resolve_evaluators(store, design["evaluators"])
    agents = stakeholder_agent_list(store, evaluators, instruction=instruction)
    labels = value_name_map(store.dimensions())
    presentations: dict[str, dict[str, Any]] = {}
    if presentation_ref:
        from .presentations import load_presentations

        presentations = load_presentations(store, presentation_ref)
        needed = {
            config_id
            for pair in design["pairs"]
            for config_id in (pair["left_config_id"], pair["right_config_id"])
        }
        missing = sorted(needed - presentations.keys())
        if missing:
            raise ZwickyError(
                f"Presentation run {presentation_ref} does not cover {len(missing)} compared configurations"
            )
    scenarios = []
    for pair in design["pairs"]:
        if presentation_ref:
            left = presentations[pair["left_config_id"]]
            right = presentations[pair["right_config_id"]]
            left_text = " ".join(left["writeup"].split())
            right_text = " ".join(right["writeup"].split())
            left_values = "\n".join(
                part for part in [f"| **{left['title']}** |" if left.get("title") else None, f"| {left_text} |"] if part
            )
            right_values = "\n".join(
                part for part in [f"| **{right['title']}** |" if right.get("title") else None, f"| {right_text} |"] if part
            )
        else:
            left_values = "\n".join(f"| • {labels.get(value, value)} |" for value in pair["left_values"])
            right_values = "\n".join(f"| • {labels.get(value, value)} |" for value in pair["right_values"])
        scenarios.append(
            Scenario(
                {
                    **pair,
                    "comparison_description": (
                        f"| **Option A** |\n|:---|\n{left_values}\n| **${pair['left_price']:g}** |\n\n"
                        f"| **Option B** |\n|:---|\n{right_values}\n| **${pair['right_price']:g}** |"
                    ),
                }
            )
        )
    options = ["Option A", "Option B", "They seem about the same"]
    if design["outside_option"]:
        options.append("Neither")
    question_text = question or "Which option would you be more likely to purchase for lunch?"
    choice_question = QuestionMultipleChoice(
        question_name="preference_choice",
        question_text=f"{question_text}\n\n{{{{ comparison_description }}}}",
        question_options=options,
    )
    survey = Survey([choice_question], name="zwicky_pairwise_preference")
    scenario_list = ScenarioList(scenarios)
    human_questions = choice_question.loop(scenario_list)
    human_survey = Survey(human_questions, name="zwicky_human_preference_elicitation")
    payload = {
        "design": design["id"],
        "evaluators": design["evaluators"],
        "instruction": instruction or DEFAULT_UTILITY_AGENT_INSTRUCTION,
        "question": question_text,
        "response_options": options,
        "presentation": presentation_ref,
    }
    assessment_id = _stable_id("preference", payload)
    destination = _assessment_path(store, assessment_id)
    destination.mkdir(parents=True, exist_ok=True)
    with redirect_stdout(StringIO()):
        agent_save = agents.git.save(str(destination / "agent_list.ep"), message="Create preference evaluators")
        scenario_save = scenario_list.git.save(str(destination / "scenario_list.ep"), message="Create preference pairs")
        survey_save = survey.git.save(str(destination / "survey.ep"), message="Create preference survey")
        human_survey_save = human_survey.git.save(
            str(destination / "human_survey.ep"), message="Create human preference survey"
        )
        jobs_save = Jobs(survey=survey, agents=agents, scenarios=scenario_list).git.save(
            str(destination / "jobs.ep"), message="Create preference jobs"
        )
    results_path = destination / "results.ep"
    humanize_schema_path = destination / "humanize.json"
    write_json(
        humanize_schema_path,
        {
            "questions": {
                item.question_name: {
                    "optional": False,
                    "format": {"type": "radio"},
                }
                for item in human_questions
            },
            "survey": {"custom_css": HUMANIZE_CHOICE_CSS},
        },
    )
    manifest = {
        "id": assessment_id,
        "type": "preference-assessment",
        "design": design["id"],
        "pair_count": design["pair_count"],
        "outside_option": design["outside_option"],
        "evaluators": design["evaluators"],
        "agents": len(agents),
        "expected_choices": len(agents) * design["pair_count"],
        "instruction": payload["instruction"],
        "question": question_text,
        "presentation": presentation_ref,
        "agent_list": agent_save["path"],
        "scenario_list": scenario_save["path"],
        "survey": survey_save["path"],
        "human_survey": human_survey_save["path"],
        "jobs": jobs_save["path"],
        "humanize_schema": str(humanize_schema_path),
        "results": str(results_path),
        "run_command": f"edsl run {jobs_save['path']} --output {results_path}",
        "humanize_validate_command": (
            f"edsl humanize schema validate --survey {human_survey_save['path']} "
            f"--schema {humanize_schema_path}"
        ),
        "humanize_preview_command": (
            f"edsl humanize preview --survey {human_survey_save['path']} "
            f"--schema {humanize_schema_path}"
        ),
        "humanize_create_command": (
            f"edsl humanize create --survey {human_survey_save['path']} "
            f"--schema {humanize_schema_path} --name \"Zwicky preference elicitation\""
        ),
        "humanize_response_command": (
            "edsl humanize responses <human-survey-uuid> --output human-responses.ep"
        ),
        "human_input_handoff": {
            "publish": "Run humanize_create_command and parse its JSON output.",
            "present": "Give the user data.respondent_url and ask them to say when the survey is complete.",
            "wait": "End the turn while the user completes the external Humanize survey.",
            "resume": "Download with humanize_response_command, then run preference ingest and preference fit.",
            "outputs": [
                "pooled choice model",
                "respondent-level preference coefficients",
                "price sensitivity and approximate willingness to pay",
                "predicted ranking of feasible configurations",
            ],
        },
    }
    write_json(destination / "manifest.json", manifest)
    return manifest


def ingest_preference_results(store: Store, assessment_ref: str, results_path: str | Path) -> dict[str, Any]:
    manifest = find_preference_assessment(store, assessment_ref)
    source = Path(results_path).expanduser().resolve()
    if not source.exists():
        raise ZwickyError(f"Preference results not found: {source}")
    destination = _assessment_path(store, manifest["id"]) / "results.ep"
    if source != destination.resolve():
        copy_ep_artifact(source, destination)
    manifest["ingested_results"] = str(destination)
    write_json(_assessment_path(store, manifest["id"]) / "manifest.json", manifest)
    return analyze_preference_results(store, manifest["id"])


def analyze_preference_results(store: Store, assessment_ref: str) -> dict[str, Any]:
    try:
        from edsl import Results
    except ImportError as exc:
        raise ZwickyError("EDSL is required to analyze preference results") from exc
    manifest = find_preference_assessment(store, assessment_ref)
    results_path = Path(manifest.get("ingested_results") or manifest["results"])
    if not results_path.exists():
        raise ZwickyError("Run and ingest the preference EDSL job before analysis")
    rows = Results.git.load(results_path).to_dicts()
    choices = []
    for row in rows:
        respondent = (
            result_value(row, "respondent_id")
            or result_value(row, "respondent_uuid")
            or result_value(row, "human_survey_respondent_uuid")
        )
        agent_id = result_value(row, "agent_name") or result_value(row, "agent_id")
        stakeholder = (
            respondent
            or result_value(row, "stakeholder_name")
            or agent_id
            or "Human respondent"
        )
        extracted = []
        choice = result_value(row, "preference_choice")
        pair_id = result_value(row, "pair_id")
        if pair_id:
            extracted.append((pair_id, choice))
        else:
            design = find_preference_design(store, manifest["design"])
            for index, pair in enumerate(design["pairs"]):
                extracted.append(
                    (pair["pair_id"], result_value(row, f"preference_choice_{index}"))
                )
        for extracted_pair_id, extracted_choice in extracted:
            if extracted_choice not in {
                "Option A", "Option B", "They seem about the same", "Neither"
            }:
                continue
            choices.append(
                {
                    "pair_id": extracted_pair_id,
                    "choice": extracted_choice,
                    "respondent_id": respondent,
                    "agent_id": agent_id,
                    "stakeholder": stakeholder,
                }
            )
    by_choice = {
        option: sum(row["choice"] == option for row in choices)
        for option in ("Option A", "Option B", "They seem about the same", "Neither")
    }
    respondent_counts: dict[str, int] = {}
    for item in choices:
        key = item["stakeholder"] or item["agent_id"] or "Respondent"
        respondent_counts[key] = respondent_counts.get(key, 0) + 1
    expected_choices = manifest["pair_count"] * len(respondent_counts)
    analysis = {
        "assessment": manifest["id"],
        "design": manifest["design"],
        "respondent_count": len(respondent_counts),
        "choices_per_respondent": respondent_counts,
        "expected_choices": expected_choices,
        "completed_choices": len(choices),
        "completion_rate": round(len(choices) / expected_choices, 4) if expected_choices else None,
        "choice_counts": by_choice,
        "choices": choices,
    }
    destination = _assessment_path(store, manifest["id"])
    write_json(destination / "analysis.json", analysis)
    write_jsonl(destination / "choices.jsonl", choices)
    manifest["analysis"] = str(destination / "analysis.json")
    manifest["choices"] = str(destination / "choices.jsonl")
    write_json(destination / "manifest.json", manifest)
    return analysis


def _softmax_fit(
    rows: list[tuple[np.ndarray, np.ndarray, int]],
    prior_precision: float,
    outside_option: bool,
    iterations: int = 80,
) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    width = len(rows[0][0])
    theta = np.zeros(width)
    precision = prior_precision * np.eye(width)
    converged = False
    for iteration in range(iterations):
        gradient = -prior_precision * theta
        information = prior_precision * np.eye(width)
        for left, right, chosen in rows:
            alternatives = np.vstack(
                [left, right, np.zeros(width)] if outside_option else [left, right]
            )
            utilities = alternatives @ theta
            utilities -= np.max(utilities)
            probabilities = np.exp(utilities)
            probabilities /= probabilities.sum()
            expected = probabilities @ alternatives
            target = (
                (alternatives[0] + alternatives[1]) / 2
                if chosen == 3
                else alternatives[chosen]
            )
            gradient += target - expected
            centered = alternatives - expected
            information += centered.T @ (probabilities[:, None] * centered)
        step = np.linalg.pinv(information) @ gradient
        theta += step
        precision = information
        if float(np.linalg.norm(step)) < 1e-7:
            converged = True
            break
    covariance = np.linalg.pinv(precision)
    correct = 0
    log_loss = 0.0
    for left, right, chosen in rows:
        alternatives = np.vstack(
            [left, right, np.zeros(width)] if outside_option else [left, right]
        )
        utilities = alternatives @ theta
        utilities -= np.max(utilities)
        probabilities = np.exp(utilities); probabilities /= probabilities.sum()
        if chosen != 3:
            correct += int(int(np.argmax(probabilities)) == chosen)
            log_loss -= math.log(max(float(probabilities[chosen]), 1e-12))
        else:
            log_loss -= 0.5 * (
                math.log(max(float(probabilities[0]), 1e-12))
                + math.log(max(float(probabilities[1]), 1e-12))
            )
    scored_accuracy_rows = sum(chosen != 3 for _, _, chosen in rows)
    return theta, covariance, {
        "iterations": iteration + 1,
        "converged": converged,
        "accuracy": round(correct / scored_accuracy_rows, 4) if scored_accuracy_rows else None,
        "log_loss": round(log_loss / len(rows), 6),
    }


def fit_preference_model(
    store: Store,
    assessment_ref: str,
    feature_model: str = "main-effects",
    prior_precision: float = 1.0,
) -> dict[str, Any]:
    manifest = find_preference_assessment(store, assessment_ref)
    analysis_path = _assessment_path(store, manifest["id"]) / "analysis.json"
    if not analysis_path.exists():
        raise ZwickyError("Analyze preference results before fitting a model")
    analysis = read_json(analysis_path, {})
    design = find_preference_design(store, manifest["design"])
    pairs = {row["pair_id"]: row for row in design["pairs"]}
    configs = {}
    for pair in design["pairs"]:
        configs[pair["left_config_id"]] = {
            "id": pair["left_config_id"], "values": pair["left_values"]
        }
        configs[pair["right_config_id"]] = {
            "id": pair["right_config_id"], "values": pair["right_values"]
        }
    schema = feature_schema(store.dimensions(), feature_model)
    rows = []
    segment_rows: dict[str, list[tuple[np.ndarray, np.ndarray, int]]] = {}
    for choice in analysis["choices"]:
        pair = pairs.get(choice["pair_id"])
        if not pair or choice["choice"] == "Neither" and not design["outside_option"]:
            continue
        left_cfg = configs[pair["left_config_id"]]
        right_cfg = configs[pair["right_config_id"]]
        left = np.concatenate([feature_matrix([left_cfg], schema)[0], [pair["left_price"]]])
        right = np.concatenate([feature_matrix([right_cfg], schema)[0], [pair["right_price"]]])
        chosen = {
            "Option A": 0,
            "Option B": 1,
            "Neither": 2,
            "They seem about the same": 3,
        }[choice["choice"]]
        item = (left, right, chosen)
        rows.append(item)
        segment_rows.setdefault(choice["stakeholder"] or choice["agent_id"] or "Evaluator", []).append(item)
    if len(rows) < 2:
        raise ZwickyError("At least two completed choices are required")
    fitted_outside_option = bool(
        design["outside_option"]
        and any(choice["choice"] == "Neither" for choice in analysis["choices"])
    )
    theta, covariance, diagnostics = _softmax_fit(
        rows, prior_precision, fitted_outside_option
    )
    augmented_schema = schema + [{"name": "price", "values": []}]
    price_coefficient = float(theta[-1])
    coefficients = [
        {"feature": feature["name"], "coefficient": round(float(value), 6)}
        for feature, value in zip(augmented_schema, theta)
    ]
    wtp = []
    if abs(price_coefficient) > 1e-9:
        for feature, value in zip(schema[1:], theta[1:-1]):
            wtp.append(
                {"feature": feature["name"], "willingness_to_pay": round(float(-value / price_coefficient), 4)}
            )
    segments = []
    for name, segment in sorted(segment_rows.items()):
        if len(segment) < 2:
            continue
        segment_theta, _, segment_diagnostics = _softmax_fit(
            segment,
            prior_precision,
            fitted_outside_option
            and any(chosen == 2 for _, _, chosen in segment),
        )
        segment_price = float(segment_theta[-1])
        segment_coefficients = [
            {"feature": feature["name"], "coefficient": round(float(value), 6)}
            for feature, value in zip(augmented_schema, segment_theta)
        ]
        segment_wtp = []
        if abs(segment_price) > 1e-9:
            segment_wtp = [
                {
                    "feature": feature["name"],
                    "willingness_to_pay": round(float(-value / segment_price), 4),
                }
                for feature, value in zip(schema[1:], segment_theta[1:-1])
            ]
        segments.append(
            {
                "segment": name,
                "choices": len(segment),
                "price_coefficient": round(segment_price, 6),
                "coefficients": segment_coefficients,
                "willingness_to_pay": segment_wtp,
                "diagnostics": segment_diagnostics,
            }
        )
    reference_price = float(np.median(design["prices"]))
    prediction_rows = []
    for config in configs.values():
        vector = np.concatenate(
            [feature_matrix([config], schema)[0], [reference_price]]
        )
        prediction_rows.append(
            {
                "config_id": config["id"],
                "values": config["values"],
                "utility": float(vector @ theta),
            }
        )
    denominator = sum(math.exp(min(30, row["utility"])) for row in prediction_rows)
    if fitted_outside_option:
        denominator += 1.0
    for row in prediction_rows:
        row["predicted_choice_share"] = round(
            math.exp(min(30, row.pop("utility"))) / denominator, 6
        )
    prediction_rows.sort(key=lambda row: -row["predicted_choice_share"])
    payload = {
        "assessment": manifest["id"],
        "feature_model": feature_model,
        "prior_precision": prior_precision,
    }
    model_id = _stable_id("preference-model", payload)
    destination = _model_path(store, model_id)
    destination.mkdir(parents=True, exist_ok=True)
    posterior_path = destination / "posterior.json"
    write_json(
        posterior_path,
        {"feature_schema": schema, "mean": theta.tolist(), "covariance": covariance.tolist()},
    )
    model = {
        "id": model_id,
        "type": "bayesian-multinomial-logit",
        "assessment": manifest["id"],
        "design": design["id"],
        "feature_model": feature_model,
        "prior_precision": prior_precision,
        "choices": len(rows),
        "outside_option": design["outside_option"],
        "outside_option_fitted": fitted_outside_option,
        "price_coefficient": round(price_coefficient, 6),
        "coefficients": coefficients,
        "willingness_to_pay": wtp,
        "segments": segments,
        "choice_share_reference_price": reference_price,
        "configuration_predictions": prediction_rows,
        "posterior": str(posterior_path),
        "diagnostics": diagnostics,
        "tradeoffs": {
            "price": "Price is modeled as a linear numeric attribute.",
            "outside_option": (
                "Neither was observed and is represented as an outside alternative with utility fixed at zero."
                if fitted_outside_option
                else "Neither was offered but never selected; the fitted likelihood is conditional on A versus B."
            ),
            "indifference": "They seem about the same contributes a fractional 50/50 A/B likelihood.",
            "regularization": f"Gaussian prior precision is {prior_precision}.",
        },
    }
    write_json(destination / "manifest.json", model)
    return model
