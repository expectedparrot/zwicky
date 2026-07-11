from __future__ import annotations

import hashlib
import html
import itertools
import json
import os
import random
import re
import shutil
import subprocess
from contextlib import redirect_stdout
from dataclasses import dataclass
from io import StringIO
from pathlib import Path
from typing import Any

from .methodology import cli_reference, guide_for_phase, interaction_guidance, method_brief, report_writing_guidance


VERDICTS = {"incompatible", "tension", "ok"}


class ZwickyError(Exception):
    pass


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.strip().lower()).strip("-")
    if not slug:
        raise ZwickyError(f"Cannot create a slug from {text!r}")
    return slug


def project_dir(start: Path | None = None) -> Path:
    current = (start or Path.cwd()).resolve()
    if (current / ".zwicky").is_dir():
        return current / ".zwicky"
    raise ZwickyError("No .zwicky project found; run `zwicky init <name> --problem \"...\"` first")


def read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if line.strip():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ZwickyError(f"Invalid JSON in {path.name}:{line_no}: {exc.msg}") from exc
    return rows


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text("".join(json.dumps(row, sort_keys=True) + "\n" for row in rows), encoding="utf-8")


def append_jsonl(path: Path, row: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, sort_keys=True) + "\n")


@dataclass
class Store:
    root: Path

    @classmethod
    def create(cls, name: str, problem: str, parent: Path | None = None) -> "Store":
        base = (parent or Path.cwd()).resolve()
        workspace = base / slugify(name)
        root = workspace / ".zwicky"
        if workspace.exists():
            raise ZwickyError(f"Project already exists: {workspace}")
        root.mkdir(parents=True)
        store = cls(root)
        write_json(store.project_path, {"name": name, "problem": problem, "status": "draft"})
        write_json(store.dimensions_path, {"dimensions": []})
        store.cca_path.touch()
        store.configs_path.touch()
        return store

    @classmethod
    def open(cls, start: Path | None = None) -> "Store":
        return cls(project_dir(start))

    @property
    def project_path(self) -> Path:
        return self.root / "project.json"

    @property
    def dimensions_path(self) -> Path:
        return self.root / "dimensions.json"

    @property
    def cca_path(self) -> Path:
        return self.root / "cca.jsonl"

    @property
    def configs_path(self) -> Path:
        return self.root / "configs.jsonl"

    @property
    def samples_path(self) -> Path:
        return self.root / "samples.jsonl"

    @property
    def stakeholders_path(self) -> Path:
        return self.root / "stakeholders.json"

    @property
    def edsl_path(self) -> Path:
        return self.root / "edsl"

    @property
    def utility_path(self) -> Path:
        return self.root / "utility"

    @property
    def workspace_path(self) -> Path:
        return self.root.parent

    def project(self) -> dict[str, Any]:
        return read_json(self.project_path, {})

    def dimensions(self) -> list[dict[str, Any]]:
        return read_json(self.dimensions_path, {"dimensions": []})["dimensions"]

    def save_dimensions(self, dimensions: list[dict[str, Any]]) -> None:
        write_json(self.dimensions_path, {"dimensions": dimensions})

    def cca(self) -> list[dict[str, Any]]:
        return read_jsonl(self.cca_path)

    def configs(self) -> list[dict[str, Any]]:
        return read_jsonl(self.configs_path)

    def save_configs(self, configs: list[dict[str, Any]]) -> None:
        write_jsonl(self.configs_path, configs)

    def samples(self) -> list[dict[str, Any]]:
        return read_jsonl(self.samples_path)

    def save_samples(self, samples: list[dict[str, Any]]) -> None:
        write_jsonl(self.samples_path, samples)

    def stakeholders(self) -> list[dict[str, Any]]:
        return read_json(self.stakeholders_path, {"stakeholders": []})["stakeholders"]

    def save_stakeholders(self, stakeholders: list[dict[str, Any]]) -> None:
        write_json(self.stakeholders_path, {"stakeholders": stakeholders})

    def utility_assessments(self) -> list[dict[str, Any]]:
        root = self.utility_path / "assessments"
        if not root.exists():
            return []
        manifests = []
        for path in sorted(root.glob("*/manifest.json")):
            manifests.append(read_json(path, {}))
        return manifests


def value_id(dim_id: str, value_name: str) -> str:
    return f"{dim_id}.{slugify(value_name)}"


def find_dimension(dimensions: list[dict[str, Any]], ref: str) -> dict[str, Any]:
    dim_slug = slugify(ref)
    matches = [dim for dim in dimensions if dim["id"] == dim_slug or dim["name"] == ref]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise ZwickyError(f"Ambiguous dimension reference: {ref}")
    raise ZwickyError(f"Unknown dimension: {ref}")


def find_value(dimensions: list[dict[str, Any]], ref: str) -> dict[str, Any]:
    ref_slug = slugify(ref)
    matches = []
    for dim in dimensions:
        for value in dim["values"]:
            if ref in {value["id"], f"{dim['id']}.{value['id'].split('.', 1)[1]}", value["name"]}:
                matches.append(value)
            elif "." not in ref and value["id"].split(".", 1)[1] == ref_slug:
                matches.append(value)
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise ZwickyError(f"Ambiguous value reference: {ref}")
    raise ZwickyError(f"Unknown value: {ref}")


def add_dimension(store: Store, name: str, values: list[str]) -> dict[str, Any]:
    dimensions = store.dimensions()
    dim_id = slugify(name)
    if any(dim["id"] == dim_id for dim in dimensions):
        raise ZwickyError(f"Dimension already exists: {dim_id}")
    dim = {"id": dim_id, "name": name, "values": []}
    for value in values:
        add_value_to_dim(dim, value)
    dimensions.append(dim)
    store.save_dimensions(dimensions)
    return dim


def add_value_to_dim(dim: dict[str, Any], value_name: str) -> dict[str, Any]:
    vid = value_id(dim["id"], value_name)
    if any(value["id"] == vid for value in dim["values"]):
        raise ZwickyError(f"Value already exists: {vid}")
    value = {"id": vid, "name": value_name, "dim_id": dim["id"]}
    dim["values"].append(value)
    return value


def add_value(store: Store, dim_ref: str, value_name: str) -> dict[str, Any]:
    dimensions = store.dimensions()
    dim = find_dimension(dimensions, dim_ref)
    value = add_value_to_dim(dim, value_name)
    store.save_dimensions(dimensions)
    return value


def remove_dimension(store: Store, dim_ref: str) -> dict[str, Any]:
    dimensions = store.dimensions()
    dim = find_dimension(dimensions, dim_ref)
    store.save_dimensions([candidate for candidate in dimensions if candidate["id"] != dim["id"]])
    return dim


def remove_value(store: Store, dim_ref: str, value_ref: str) -> dict[str, Any]:
    dimensions = store.dimensions()
    dim = find_dimension(dimensions, dim_ref)
    value = find_value([dim], value_ref)
    dim["values"] = [candidate for candidate in dim["values"] if candidate["id"] != value["id"]]
    store.save_dimensions(dimensions)
    return value


def pair_key(a: str, b: str) -> str:
    return "|".join(sorted([a, b]))


def latest_cca(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    latest: dict[str, dict[str, Any]] = {}
    for row in rows:
        latest[pair_key(row["a"], row["b"])] = row
    return latest


def set_cca(store: Store, ref_a: str, ref_b: str, verdict: str, reason: str = "") -> dict[str, Any]:
    if verdict not in VERDICTS:
        raise ZwickyError(f"Unknown verdict {verdict!r}; expected one of {sorted(VERDICTS)}")
    dimensions = store.dimensions()
    a = find_value(dimensions, ref_a)
    b = find_value(dimensions, ref_b)
    if a["dim_id"] == b["dim_id"]:
        raise ZwickyError("CCA judgments must be between values from different dimensions")
    row = {"a": a["id"], "b": b["id"], "verdict": verdict, "reason": reason}
    append_jsonl(store.cca_path, row)
    return row


def copy_ep_artifact(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        if destination.exists():
            shutil.rmtree(destination)
        shutil.copytree(source, destination)
    else:
        shutil.copy2(source, destination)


def add_stakeholder(
    store: Store,
    name: str,
    description: str,
    kind: str = "stakeholder",
    agent_list_path: str | Path | None = None,
) -> dict[str, Any]:
    stakeholders = store.stakeholders()
    stakeholder_id = slugify(name)
    if any(stakeholder["id"] == stakeholder_id for stakeholder in stakeholders):
        raise ZwickyError(f"Stakeholder already exists: {stakeholder_id}")
    stakeholder = {
        "id": stakeholder_id,
        "name": name,
        "description": description,
        "kind": kind,
    }
    if agent_list_path is not None:
        source = Path(agent_list_path).expanduser()
        if not source.is_absolute():
            source = Path.cwd() / source
        if not source.exists():
            raise ZwickyError(f"AgentList artifact not found: {source}")
        destination = store.edsl_path / "stakeholders" / stakeholder_id / "agent_list.ep"
        copy_ep_artifact(source, destination)
        stakeholder["agent_list"] = str(destination.relative_to(store.root))
    stakeholders.append(stakeholder)
    store.save_stakeholders(stakeholders)
    return stakeholder


def remove_stakeholder(store: Store, ref: str) -> dict[str, Any]:
    stakeholders = store.stakeholders()
    ref_slug = slugify(ref)
    matches = [stakeholder for stakeholder in stakeholders if stakeholder["id"] == ref_slug or stakeholder["name"] == ref]
    if len(matches) != 1:
        raise ZwickyError(f"Unknown stakeholder: {ref}")
    store.save_stakeholders([stakeholder for stakeholder in stakeholders if stakeholder["id"] != matches[0]["id"]])
    return matches[0]


def cca_gaps(store: Store) -> list[dict[str, str]]:
    dimensions = store.dimensions()
    judged = set(latest_cca(store.cca()).keys())
    gaps: list[dict[str, str]] = []
    for dim_a, dim_b in itertools.combinations(dimensions, 2):
        for value_a in dim_a["values"]:
            for value_b in dim_b["values"]:
                if pair_key(value_a["id"], value_b["id"]) not in judged:
                    gaps.append({"a": value_a["id"], "b": value_b["id"]})
    return gaps


def config_id(value_ids: list[str]) -> str:
    digest = hashlib.sha1(json.dumps(sorted(value_ids), separators=(",", ":")).encode("utf-8")).hexdigest()
    return digest[:12]


def validate_config_inputs(store: Store) -> list[dict[str, Any]]:
    dimensions = store.dimensions()
    if not dimensions:
        raise ZwickyError("Add at least one dimension before generating configurations")
    empty = [dim["id"] for dim in dimensions if not dim["values"]]
    if empty:
        raise ZwickyError(f"Dimensions without values: {', '.join(empty)}")
    return dimensions


def incompatible_pair_keys(store: Store) -> set[str]:
    judgments = latest_cca(store.cca())
    return {key for key, row in judgments.items() if row["verdict"] == "incompatible"}


def tension_rows_by_pair(store: Store) -> dict[str, dict[str, Any]]:
    judgments = latest_cca(store.cca())
    return {key: row for key, row in judgments.items() if row["verdict"] == "tension"}


def make_config(value_ids: list[str], tensions: dict[str, dict[str, Any]], promising: bool = False) -> dict[str, Any]:
    pair_keys = {pair_key(a, b) for a, b in itertools.combinations(value_ids, 2)}
    return {
        "id": config_id(value_ids),
        "values": list(value_ids),
        "tensions": [tensions[key] for key in sorted(pair_keys & set(tensions))],
        "promising": promising,
    }


def iter_feasible_configs(store: Store) -> Any:
    dimensions = validate_config_inputs(store)
    incompatible = incompatible_pair_keys(store)
    tensions = tension_rows_by_pair(store)

    def extend(index: int, chosen: list[str]) -> Any:
        if index == len(dimensions):
            yield make_config(chosen, tensions)
            return

        for value in dimensions[index]["values"]:
            value_id_ = value["id"]
            if any(pair_key(value_id_, prior) in incompatible for prior in chosen):
                continue
            chosen.append(value_id_)
            yield from extend(index + 1, chosen)
            chosen.pop()

    yield from extend(0, [])


def generate_configs(store: Store) -> list[dict[str, Any]]:
    validate_config_inputs(store)

    old_promising = {cfg["id"]: cfg.get("promising", False) for cfg in store.configs()}
    configs = []
    for cfg in iter_feasible_configs(store):
        cfg["promising"] = old_promising.get(cfg["id"], False)
        configs.append(cfg)
    store.save_configs(configs)
    return configs


def promote_config(store: Store, cfg_id: str, promising: bool) -> dict[str, Any]:
    configs = store.configs()
    for cfg in configs:
        if cfg["id"] == cfg_id:
            cfg["promising"] = promising
            store.save_configs(configs)
            return cfg
    raise ZwickyError(f"Unknown configuration: {cfg_id}")


def config_stats(store: Store) -> dict[str, Any]:
    dimensions = store.dimensions()
    total_possible = 1
    for dim in dimensions:
        total_possible *= max(len(dim["values"]), 1)
    configs = store.configs()
    samples = store.samples()
    utility_assessments = store.utility_assessments()
    return {
        "dimensions": len(dimensions),
        "values": sum(len(dim["values"]) for dim in dimensions),
        "cca_judgments": len(latest_cca(store.cca())),
        "cca_gaps": len(cca_gaps(store)),
        "total_possible": total_possible if dimensions else 0,
        "surviving": len(configs),
        "promising": sum(1 for cfg in configs if cfg.get("promising")),
        "samples": len(samples),
        "utility_assessments": len(utility_assessments),
    }


def sample_id(method: str, size: int, seed: int | None, strength: int, config_ids: list[str]) -> str:
    payload = {
        "method": method,
        "size": size,
        "seed": seed,
        "strength": strength,
        "config_ids": config_ids,
    }
    digest = hashlib.sha1(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    return f"sample-{digest[:8]}"


def config_pair_keys(cfg: dict[str, Any]) -> set[str]:
    return {pair_key(a, b) for a, b in itertools.combinations(cfg["values"], 2)}


def coverage_diagnostics(dimensions: list[dict[str, Any]], candidates: list[dict[str, Any]], selected: list[dict[str, Any]]) -> dict[str, Any]:
    all_values = {value["id"] for dim in dimensions for value in dim["values"]}
    selected_values = {value_id for cfg in selected for value_id in cfg["values"]}
    feasible_pairs = set()
    selected_pairs = set()
    for cfg in candidates:
        feasible_pairs.update(config_pair_keys(cfg))
    for cfg in selected:
        selected_pairs.update(config_pair_keys(cfg))
    return {
        "value_count": len(all_values),
        "values_covered": len(selected_values),
        "value_coverage": round(len(selected_values) / len(all_values), 4) if all_values else 0,
        "feasible_pair_count": len(feasible_pairs),
        "pairs_covered": len(selected_pairs & feasible_pairs),
        "pair_coverage": round(len(selected_pairs & feasible_pairs) / len(feasible_pairs), 4) if feasible_pairs else 0,
    }


def select_random_sample(candidates: list[dict[str, Any]], size: int, rng: random.Random) -> list[dict[str, Any]]:
    if size >= len(candidates):
        shuffled = list(candidates)
        rng.shuffle(shuffled)
        return shuffled
    return rng.sample(candidates, size)


def select_coverage_sample(candidates: list[dict[str, Any]], size: int, rng: random.Random) -> list[dict[str, Any]]:
    if size >= len(candidates):
        shuffled = list(candidates)
        rng.shuffle(shuffled)
        return shuffled

    remaining = list(candidates)
    rng.shuffle(remaining)
    selected: list[dict[str, Any]] = []
    covered_pairs: set[str] = set()
    while remaining and len(selected) < size:
        best_index = 0
        best_gain = -1
        best_value_gain = -1
        covered_values = {value_id for cfg in selected for value_id in cfg["values"]}
        for index, cfg in enumerate(remaining):
            pairs = config_pair_keys(cfg)
            gain = len(pairs - covered_pairs)
            value_gain = len(set(cfg["values"]) - covered_values)
            if (gain, value_gain) > (best_gain, best_value_gain):
                best_index = index
                best_gain = gain
                best_value_gain = value_gain
        chosen = remaining.pop(best_index)
        selected.append(chosen)
        covered_pairs.update(config_pair_keys(chosen))
    return selected


def create_sample(store: Store, method: str, size: int, seed: int | None = None, strength: int = 2) -> dict[str, Any]:
    if method not in {"random", "coverage"}:
        raise ZwickyError("Unknown sample method; expected random or coverage")
    if size <= 0:
        raise ZwickyError("Sample size must be positive")
    if method == "coverage" and strength != 2:
        raise ZwickyError("Only coverage strength 2 is currently supported")

    dimensions = validate_config_inputs(store)
    candidates = list(iter_feasible_configs(store))
    if not candidates:
        raise ZwickyError("No feasible configurations available to sample")

    rng = random.Random(seed)
    if method == "random":
        selected = select_random_sample(candidates, size, rng)
    else:
        selected = select_coverage_sample(candidates, size, rng)

    selected = sorted(selected, key=lambda cfg: cfg["id"])
    config_ids = [cfg["id"] for cfg in selected]
    diagnostics = coverage_diagnostics(dimensions, candidates, selected)
    diagnostics["requested_size"] = size
    diagnostics["actual_size"] = len(selected)
    diagnostics["candidate_count"] = len(candidates)
    if len(selected) < size:
        diagnostics["warning"] = "Requested sample size exceeded feasible candidate count; returned all feasible configurations."

    sample = {
        "id": sample_id(method, size, seed, strength, config_ids),
        "method": method,
        "size": len(selected),
        "requested_size": size,
        "seed": seed,
        "strength": strength if method == "coverage" else None,
        "candidate_source": {
            "kind": "all-feasible",
            "candidate_count": len(candidates),
        },
        "diagnostics": diagnostics,
        "configurations": [
            {
                "id": cfg["id"],
                "values": cfg["values"],
                "tensions": cfg.get("tensions", []),
            }
            for cfg in selected
        ],
    }

    samples = store.samples()
    existing = {item["id"]: item for item in samples}
    if sample["id"] in existing:
        return existing[sample["id"]]
    samples.append(sample)
    store.save_samples(samples)
    return sample


def find_sample(store: Store, sample_ref: str) -> dict[str, Any]:
    matches = [sample for sample in store.samples() if sample["id"] == sample_ref]
    if len(matches) != 1:
        raise ZwickyError(f"Unknown sample: {sample_ref}")
    return matches[0]


def sample_stats(store: Store, sample_ref: str) -> dict[str, Any]:
    sample = find_sample(store, sample_ref)
    return {
        "id": sample["id"],
        "method": sample["method"],
        "size": sample["size"],
        "candidate_source": sample["candidate_source"],
        "diagnostics": sample["diagnostics"],
    }


def export_sample(store: Store, sample_ref: str, path: str | Path) -> dict[str, Any]:
    sample = find_sample(store, sample_ref)
    output_path = report_output_path(store, path)
    write_json(output_path, sample)
    return {"path": str(output_path), "sample": sample["id"], "format": "sample-json"}


def selected_configurations(store: Store, sample_ref: str | None, all_configs: bool = False) -> tuple[str, list[dict[str, Any]]]:
    if sample_ref and all_configs:
        raise ZwickyError("Choose either --sample or --all-configs, not both")
    if sample_ref:
        sample = find_sample(store, sample_ref)
        return sample["id"], sample["configurations"]
    if all_configs:
        configs = store.configs()
        if not configs:
            configs = generate_configs(store)
        return "all-configs", configs
    raise ZwickyError("Specify --sample <sample-id> or --all-configs")


def utility_assessment_id(
    mode: str,
    scale: int,
    stakeholder_ids: list[str],
    config_ids: list[str],
    source: str,
) -> str:
    payload = {
        "mode": mode,
        "scale": scale,
        "stakeholder_ids": stakeholder_ids,
        "config_ids": config_ids,
        "source": source,
    }
    digest = hashlib.sha1(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    return f"utility-{digest[:8]}"


def utility_assessment_dir(store: Store, assessment_id: str) -> Path:
    return store.utility_path / "assessments" / assessment_id


def find_utility_assessment(store: Store, assessment_ref: str) -> dict[str, Any]:
    manifest_path = utility_assessment_dir(store, assessment_ref) / "manifest.json"
    if not manifest_path.exists():
        raise ZwickyError(f"Unknown utility assessment: {assessment_ref}")
    return read_json(manifest_path, {})


def stakeholder_agent_list(store: Store, stakeholders: list[dict[str, Any]]) -> Any:
    try:
        from edsl import Agent, AgentList
    except ImportError as exc:
        raise ZwickyError("EDSL is not installed; install edsl to build utility assessments") from exc

    agents = []
    for stakeholder in stakeholders:
        agent_list_ref = stakeholder.get("agent_list")
        if agent_list_ref:
            source = store.root / agent_list_ref
            try:
                loaded = AgentList.git.load(source)
            except Exception as exc:
                raise ZwickyError(f"Could not load AgentList for stakeholder {stakeholder['id']}: {exc}") from exc
            agents.extend(list(loaded))
            continue
        agents.append(
            Agent(
                name=stakeholder["id"],
                traits={
                    "stakeholder_id": stakeholder["id"],
                    "stakeholder_name": stakeholder["name"],
                    "stakeholder_description": stakeholder["description"],
                    "stakeholder_kind": stakeholder.get("kind", "stakeholder"),
                },
                instruction=(
                    "You are evaluating product or feature configurations from the perspective "
                    "of the stakeholder described in your traits. Assign utility ratings by "
                    "considering usefulness, willingness to adopt, feasibility concerns, and "
                    "strategic value for that stakeholder. Explain tradeoffs plainly."
                ),
            )
        )
    return AgentList(agents)


def config_description(cfg: dict[str, Any], labels: dict[str, str]) -> str:
    values = "\n".join(f"- {labels.get(value_id, value_id)}" for value_id in cfg["values"])
    tensions = cfg.get("tensions") or []
    if tensions:
        tension_text = "\n".join(
            f"- {labels.get(row['a'], row['a'])} + {labels.get(row['b'], row['b'])}: {row.get('reason', '')}"
            for row in tensions
        )
    else:
        tension_text = "- No recorded tensions."
    return f"Configuration ID: {cfg['id']}\n\nValues:\n{values}\n\nKnown tensions:\n{tension_text}"


def build_utility_assessment(
    store: Store,
    sample_ref: str | None = None,
    all_configs: bool = False,
    mode: str = "rate",
    scale: int = 7,
) -> dict[str, Any]:
    if mode != "rate":
        raise ZwickyError("Only utility mode 'rate' is currently supported")
    if scale < 2:
        raise ZwickyError("Utility scale must be at least 2")
    try:
        from edsl import Jobs, QuestionFreeText, QuestionLinearScale, Scenario, ScenarioList, Survey
    except ImportError as exc:
        raise ZwickyError("EDSL is not installed; install edsl to build utility assessments") from exc

    stakeholders = store.stakeholders()
    if not stakeholders:
        raise ZwickyError("Add at least one stakeholder before building a utility assessment")
    source, configs = selected_configurations(store, sample_ref, all_configs)
    if not configs:
        raise ZwickyError("No configurations available for utility assessment")

    labels = value_name_map(store.dimensions())
    agents = stakeholder_agent_list(store, stakeholders)
    scenarios = ScenarioList(
        [
            Scenario(
                {
                    "config_id": cfg["id"],
                    "source": source,
                    "values": [labels.get(value_id, value_id) for value_id in cfg["values"]],
                    "value_ids": cfg["values"],
                    "tensions": cfg.get("tensions", []),
                }
            )
            for cfg in configs
        ]
    )
    questions = []
    for cfg in configs:
        q_suffix = cfg["id"].replace("-", "_")
        description = config_description(cfg, labels)
        questions.append(
            QuestionLinearScale(
                question_name=f"utility_{q_suffix}",
                question_text=(
                    "Rate the utility of this complete product or feature configuration for your "
                    "stakeholder perspective. Use the full scale where higher means the configuration "
                    "is more useful, attractive, adoptable, or strategically valuable.\n\n"
                    f"{description}"
                ),
                question_options=list(range(1, scale + 1)),
                option_labels={1: "very low utility", scale: "very high utility"},
                include_comment=True,
            )
        )
        questions.append(
            QuestionFreeText(
                question_name=f"rationale_{q_suffix}",
                question_text=(
                    "Explain the rating for this configuration. Name the main strengths, objections, "
                    "missing details, and any interaction between choices that changes your judgment.\n\n"
                    f"{description}"
                ),
            )
        )
    survey = Survey(questions, name="zwicky_configuration_utility")
    jobs = Jobs(survey=survey, agents=agents)

    stakeholder_ids = [stakeholder["id"] for stakeholder in stakeholders]
    config_ids = [cfg["id"] for cfg in configs]
    assessment_id = utility_assessment_id(mode, scale, stakeholder_ids, config_ids, source)
    assessment_dir = utility_assessment_dir(store, assessment_id)
    assessment_dir.mkdir(parents=True, exist_ok=True)

    agent_base = assessment_dir / "agent_list.ep"
    scenario_base = assessment_dir / "scenario_list.ep"
    survey_base = assessment_dir / "survey.ep"
    jobs_base = assessment_dir / "jobs.ep"
    results_base = assessment_dir / "results.ep"
    with redirect_stdout(StringIO()):
        agent_save = agents.git.save(str(agent_base), message="Create utility stakeholder agent list")
        scenario_save = scenarios.git.save(str(scenario_base), message="Create utility configuration scenarios")
        survey_save = survey.git.save(str(survey_base), message="Create utility assessment survey")
        jobs_save = jobs.git.save(str(jobs_base), message="Create utility assessment jobs")

    manifest = {
        "id": assessment_id,
        "type": "utility",
        "mode": mode,
        "scale": scale,
        "source": source,
        "agent_list": agent_save["path"],
        "scenario_list": scenario_save["path"],
        "survey": survey_save["path"],
        "jobs": jobs_save["path"],
        "results": str(results_base),
        "stakeholders": len(stakeholders),
        "agents": len(agents),
        "configurations": len(configs),
        "questions": len(questions),
        "configuration_ids": config_ids,
        "save_format": "edsl_git_ep",
        "run_command": f"edsl run {jobs_base} --output {results_base}",
        "run_contract": {
            "owner": "agent",
            "instruction": (
                "Zwicky has created the EDSL jobs package. The driving agent should run it "
                "directly with EDSL in its own environment, save results to the provided "
                "results path, then return to Zwicky for analysis and reporting."
            ),
            "jobs": str(jobs_base),
            "results": str(results_base),
        },
        "next_steps": [
            f"Run `edsl run {jobs_base} --output {results_base}`.",
            f"Run `zwicky utility ingest {assessment_id} --results {results_base}`.",
            f"Run `zwicky utility report {assessment_id}` to write an HTML report.",
        ],
    }
    write_json(assessment_dir / "manifest.json", manifest)
    preview = render_utility_assessment_preview(store, assessment_id, "utility-assessment.html")
    return {**manifest, "manifest": str(assessment_dir / "manifest.json"), "preview": preview["path"]}


def ingest_utility_results(store: Store, assessment_ref: str, results_path: str | Path) -> dict[str, Any]:
    manifest = find_utility_assessment(store, assessment_ref)
    assessment_dir = utility_assessment_dir(store, manifest["id"])
    source = Path(results_path).expanduser()
    if not source.is_absolute():
        source = store.workspace_path / source
    if not source.exists():
        raise ZwickyError(f"Utility results not found: {source}")
    destination = assessment_dir / "results.ep"
    if source.resolve() != destination.resolve():
        copy_ep_artifact(source, destination)
    manifest["results"] = str(destination)
    write_json(assessment_dir / "manifest.json", manifest)
    analysis = analyze_utility_results(store, manifest["id"])
    return {
        "assessment": manifest["id"],
        "results": str(destination),
        "analysis": analysis["path"],
        "rows": analysis["rows"],
    }


def run_utility_assessment(store: Store, assessment_ref: str, model: str | None = None) -> dict[str, Any]:
    try:
        from edsl import Results
    except ImportError as exc:
        raise ZwickyError("EDSL is not installed; install edsl to run utility assessments") from exc

    manifest = find_utility_assessment(store, assessment_ref)
    assessment_dir = utility_assessment_dir(store, manifest["id"])
    load_dotenv(store.workspace_path / ".env")
    jobs_path = assessment_dir / "jobs.ep"
    if not jobs_path.exists():
        raise ZwickyError(f"No utility jobs found for assessment {manifest['id']}")
    results_path = assessment_dir / "results.ep"
    if results_path.exists():
        results_path.unlink()
    cmd = [
        "edsl",
        "run",
        str(jobs_path),
        "--output",
        str(results_path),
        "--no_progress",
        "--remote_inference_description",
        f"zwicky utility assessment: {store.project().get('name', store.workspace_path.name)}",
        "--results_description",
        f"zwicky utility results: {store.project().get('name', store.workspace_path.name)}",
    ]
    if model:
        cmd.extend(["--model", model])
    completed = subprocess.run(
        cmd,
        cwd=store.workspace_path,
        env=os.environ.copy(),
        text=True,
        capture_output=True,
    )
    if completed.returncode != 0:
        message = completed.stderr.strip() or completed.stdout.strip() or "EDSL CLI run failed"
        raise ZwickyError(message)
    try:
        results = Results.git.load(results_path)
    except Exception as exc:
        raise ZwickyError(
            f"EDSL CLI completed but results could not be loaded from {results_path}: {exc}"
        ) from exc

    analysis = analyze_utility_results(store, manifest["id"], results=results)
    manifest.update(
        {
            "results": str(results_path),
            "analysis": analysis["path"],
            "result_rows": len(results),
            "run_model": model or "edsl default",
            "run_command": " ".join(cmd),
        }
    )
    write_json(assessment_dir / "manifest.json", manifest)
    report = render_utility_report(store, manifest["id"], "utility-results.html")
    return {
        "assessment": manifest["id"],
        "results": str(results_path),
        "analysis": analysis["path"],
        "report": report["path"],
        "result_rows": len(results),
        "run_model": model or "edsl default",
    }


def coerce_score(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def analyze_utility_rows(store: Store, manifest: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    labels = value_name_map(store.dimensions())
    configs = {cfg["id"]: cfg for cfg in selected_configurations(store, manifest.get("source") if manifest.get("source") != "all-configs" else None, manifest.get("source") == "all-configs")[1]}
    config_summaries = []
    stakeholder_summaries: dict[str, dict[str, Any]] = {}
    value_rollups: dict[str, list[float]] = {}
    scale = manifest.get("scale", 7)

    for config_id in manifest.get("configuration_ids", []):
        question = f"utility_{config_id.replace('-', '_')}"
        rationale_question = f"rationale_{config_id.replace('-', '_')}"
        scored_rows = []
        scores = []
        rationales = []
        for row in rows:
            score = coerce_score(row.get(question))
            if score is None:
                continue
            stakeholder = row.get("stakeholder_name") or row.get("agent_name") or row.get("agent_instruction") or "Stakeholder"
            scores.append(score)
            scored_rows.append({"stakeholder": stakeholder, "score": score, "rationale": row.get(rationale_question, "")})
            if row.get(rationale_question):
                rationales.append({"stakeholder": stakeholder, "text": row[rationale_question]})
            stakeholder_summary = stakeholder_summaries.setdefault(
                stakeholder,
                {"stakeholder": stakeholder, "scores": [], "top_configurations": []},
            )
            stakeholder_summary["scores"].append({"config_id": config_id, "score": score})
        cfg = configs.get(config_id, {"id": config_id, "values": []})
        for value_id in cfg.get("values", []):
            value_rollups.setdefault(value_id, []).extend(scores)
        mean_score = round(sum(scores) / len(scores), 4) if scores else None
        config_summaries.append(
            {
                "config_id": config_id,
                "values": [labels.get(value_id, value_id) for value_id in cfg.get("values", [])],
                "mean_score": mean_score,
                "ratings": len(scores),
                "by_stakeholder": scored_rows,
                "rationales": rationales,
            }
        )

    config_summaries.sort(key=lambda item: (-(item["mean_score"] or -1), item["config_id"]))
    for summary in stakeholder_summaries.values():
        summary["top_configurations"] = sorted(summary["scores"], key=lambda item: (-item["score"], item["config_id"]))[:5]
        if summary["scores"]:
            summary["mean_score"] = round(sum(item["score"] for item in summary["scores"]) / len(summary["scores"]), 4)
        else:
            summary["mean_score"] = None
        del summary["scores"]
    value_summaries = [
        {
            "value_id": value_id,
            "label": labels.get(value_id, value_id),
            "mean_score": round(sum(scores) / len(scores), 4) if scores else None,
            "ratings": len(scores),
        }
        for value_id, scores in value_rollups.items()
    ]
    value_summaries.sort(key=lambda item: (-(item["mean_score"] or -1), item["label"]))
    return {
        "assessment": manifest["id"],
        "mode": manifest.get("mode", "rate"),
        "scale": scale,
        "rows": len(rows),
        "top_configurations": config_summaries,
        "stakeholders": sorted(stakeholder_summaries.values(), key=lambda item: item["stakeholder"]),
        "value_rollups": value_summaries,
    }


def analyze_utility_results(store: Store, assessment_ref: str, results: Any | None = None) -> dict[str, Any]:
    try:
        from edsl import Results
    except ImportError as exc:
        if results is None:
            raise ZwickyError("EDSL is not installed; install edsl to analyze utility assessments") from exc
        Results = None

    manifest = find_utility_assessment(store, assessment_ref)
    assessment_dir = utility_assessment_dir(store, manifest["id"])
    if results is None:
        results_path = Path(manifest.get("results", assessment_dir / "results.ep"))
        if not results_path.exists():
            raise ZwickyError(
                f"No utility results found for assessment {manifest['id']}; run the EDSL jobs package, "
                f"then use `zwicky utility ingest {manifest['id']} --results <results.ep>`"
            )
        results = Results.git.load(results_path)
    rows = results.to_dicts()
    analysis = analyze_utility_rows(store, manifest, rows)
    analysis_path = assessment_dir / "analysis.json"
    write_json(analysis_path, analysis)
    manifest["analysis"] = str(analysis_path)
    write_json(assessment_dir / "manifest.json", manifest)
    return {"assessment": manifest["id"], "path": str(analysis_path), "rows": len(rows)}


def render_utility_assessment_preview(store: Store, assessment_ref: str, path: str | Path) -> dict[str, Any]:
    manifest = find_utility_assessment(store, assessment_ref)
    output_path = report_output_path(store, path)
    config_rows = "".join(
        "<tr>"
        f"<td><code>{esc(config_id)}</code></td>"
        f"<td>Pending utility ratings</td>"
        "</tr>"
        for config_id in manifest.get("configuration_ids", [])
    )
    document = f"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Utility Assessment</title>
<style>
body {{ margin:0; background:#fafaf9; color:#1a1a1a; font:15px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif; }}
body::before {{ content:"Expected Parrot"; display:block; background:#428a5f; color:white; font-family:Georgia,"Times New Roman",serif; font-weight:700; padding:.6rem 1.5rem; }}
main {{ max-width:1040px; margin:0 auto; padding:3rem 1.5rem; }}
h1,h2 {{ font-family:Georgia,"Times New Roman",serif; }}
h1 {{ margin:0 0 .5rem; }}
h2 {{ color:#428a5f; border-bottom:1px solid #e0e0e0; padding-bottom:.4rem; margin-top:2rem; }}
table {{ width:100%; border-collapse:collapse; background:white; border:1px solid #e0e0e0; }}
th,td {{ border-top:1px solid #e0e0e0; padding:.65rem .75rem; text-align:left; }}
th {{ background:#428a5f; color:white; }}
.meta {{ color:#666; }}
</style></head>
<body><main>
<h1>Utility Assessment</h1>
<p class="meta">{esc(store.project().get('problem', 'No decision question recorded.'))}</p>
<p>This assessment asks registered stakeholders or digital twins to rate complete feasible configurations on a {esc(manifest.get('scale', 7))}-point utility scale and explain their reasoning.</p>
<h2>Assessment</h2>
<p><strong>ID:</strong> <code>{esc(manifest['id'])}</code><br><strong>Source:</strong> {esc(manifest.get('source', ''))}<br><strong>Stakeholders:</strong> {esc(manifest.get('stakeholders', 0))}<br><strong>Agents:</strong> {esc(manifest.get('agents', 0))}<br><strong>Configurations:</strong> {esc(manifest.get('configurations', 0))}</p>
<h2>Configurations</h2>
<table><thead><tr><th>Configuration</th><th>Status</th></tr></thead><tbody>{config_rows}</tbody></table>
</main></body></html>
"""
    output_path.write_text(document, encoding="utf-8")
    return {"path": str(output_path), "format": "utility-assessment", "assessment": manifest["id"]}


def render_utility_report(store: Store, assessment_ref: str, path: str | Path = "utility-results.html") -> dict[str, Any]:
    manifest = find_utility_assessment(store, assessment_ref)
    assessment_dir = utility_assessment_dir(store, manifest["id"])
    analysis_path = assessment_dir / "analysis.json"
    if not analysis_path.exists():
        analyze_utility_results(store, manifest["id"])
    analysis = read_json(analysis_path, {})
    output_path = report_output_path(store, path)

    config_cards = ""
    for rank, cfg in enumerate(analysis.get("top_configurations", []), start=1):
        rating_rows = "".join(
            "<tr>"
            f"<td>{esc(item.get('stakeholder', 'Stakeholder'))}</td>"
            f"<td>{esc(item.get('score', ''))}</td>"
            f"<td>{esc(item.get('rationale', ''))}</td>"
            "</tr>"
            for item in cfg.get("by_stakeholder", [])
        )
        values = "".join(f"<li>{esc(value)}</li>" for value in cfg.get("values", []))
        config_cards += (
            "<section class=\"card\">"
            f"<h3>{rank}. <code>{esc(cfg['config_id'])}</code></h3>"
            f"<p class=\"score\">Mean utility: {esc(cfg.get('mean_score'))} / {esc(analysis.get('scale'))}</p>"
            f"<ul>{values}</ul>"
            "<table><thead><tr><th>Stakeholder</th><th>Score</th><th>Rationale</th></tr></thead>"
            f"<tbody>{rating_rows}</tbody></table>"
            "</section>"
        )
    value_rows = "".join(
        "<tr>"
        f"<td>{esc(item['label'])}</td>"
        f"<td>{esc(item.get('mean_score'))}</td>"
        f"<td>{esc(item.get('ratings'))}</td>"
        "</tr>"
        for item in analysis.get("value_rollups", [])
    )
    document = f"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Utility Results</title>
<style>
:root {{ --bg:#fafaf9; --fg:#1a1a1a; --muted:#666; --line:#e0e0e0; --brand:#428a5f; --paper:white; --soft:#f0f7f2; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--bg); color:var(--fg); font:14px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif; }}
body::before {{ content:"Expected Parrot"; display:block; background:var(--brand); color:white; font-family:Georgia,"Times New Roman",serif; font-weight:700; padding:.6rem 1.5rem; }}
main {{ max-width:1200px; margin:0 auto; padding:3rem 1.5rem; }}
header {{ text-align:center; border-bottom:1px solid var(--line); padding-bottom:2rem; margin-bottom:2rem; }}
h1,h2,h3 {{ font-family:Georgia,"Times New Roman",serif; line-height:1.25; }}
h1 {{ margin:0 0 .5rem; font-size:2.25rem; }}
h2 {{ color:var(--brand); border-bottom:1px solid var(--line); padding-bottom:.4rem; margin-top:2.25rem; }}
h3 {{ margin:.2rem 0 .7rem; }}
table {{ width:100%; border-collapse:collapse; background:var(--paper); border:1px solid var(--line); margin-top:1rem; }}
th,td {{ border-top:1px solid var(--line); padding:.6rem .75rem; text-align:left; vertical-align:top; }}
th {{ background:var(--brand); color:white; font-size:.78rem; text-transform:uppercase; letter-spacing:.05em; }}
.card {{ background:var(--paper); border:1px solid var(--line); border-radius:8px; padding:1.25rem; margin:1rem 0; box-shadow:0 1px 3px rgba(0,0,0,.08); }}
.meta {{ color:var(--muted); }}
.score {{ background:var(--soft); border-left:4px solid var(--brand); padding:.6rem .8rem; font-weight:700; }}
code {{ background:#f5f5f4; padding:.15em .35em; border-radius:4px; }}
</style></head>
<body><main>
<header>
<h1>Utility Results</h1>
<p class="meta">{esc(store.project().get('problem', 'No decision question recorded.'))}</p>
</header>
<p>This report summarizes stakeholder or digital-twin utility ratings for complete feasible configurations. Higher scores indicate higher utility on the assessment scale.</p>
<section>
<h2>Top Configurations</h2>
{config_cards or '<p class="meta">No utility scores available.</p>'}
</section>
<section>
<h2>Value-Level Rollups</h2>
<table><thead><tr><th>Value</th><th>Mean Utility</th><th>Ratings</th></tr></thead><tbody>{value_rows}</tbody></table>
</section>
</main></body></html>
"""
    output_path.write_text(document, encoding="utf-8")
    return {"path": str(output_path), "format": "utility-results", "assessment": manifest["id"]}


def build_edsl_flow(store: Store) -> dict[str, Any]:
    try:
        from edsl import Agent, AgentList, Jobs, QuestionFreeText, QuestionRank, Scenario, ScenarioList, Survey
    except ImportError as exc:
        raise ZwickyError("EDSL is not installed; install edsl to build stakeholder evaluation artifacts") from exc

    stakeholders = store.stakeholders()
    dimensions = store.dimensions()
    if not stakeholders:
        raise ZwickyError("Add at least one stakeholder before building EDSL artifacts")
    if not dimensions:
        raise ZwickyError("Add dimensions before building EDSL artifacts")
    empty = [dim["id"] for dim in dimensions if not dim["values"]]
    if empty:
        raise ZwickyError(f"Dimensions without values: {', '.join(empty)}")

    edsl_dir = store.edsl_path
    edsl_dir.mkdir(parents=True, exist_ok=True)
    agents = AgentList(
        [
            Agent(
                name=stakeholder["id"],
                traits={
                    "stakeholder_name": stakeholder["name"],
                    "stakeholder_description": stakeholder["description"],
                    "stakeholder_kind": stakeholder.get("kind", "stakeholder"),
                },
                instruction=(
                    "You are evaluating product or feature design options from the perspective "
                    "of the stakeholder described in your traits. Rank options by what would "
                    "best serve that stakeholder's goals, constraints, and concerns. Explain "
                    "tradeoffs plainly."
                ),
            )
            for stakeholder in stakeholders
        ]
    )
    scenarios = ScenarioList(
        [
            Scenario(
                {
                    "dimension_id": dim["id"],
                    "dimension_name": dim["name"],
                    "dimension_context": (
                        "Rank the levels for this dimension from the perspective of the stakeholder. "
                        "Higher-ranked levels should be more useful, acceptable, strategically important, "
                        "or otherwise preferred for that stakeholder."
                    ),
                    "levels": [value["name"] for value in dim["values"]],
                    "level_ids": [value["id"] for value in dim["values"]],
                }
            )
            for dim in dimensions
        ]
    )
    questions = []
    for dim in dimensions:
        options = [value["name"] for value in dim["values"]]
        questions.append(
            QuestionRank(
                question_name=f"rank_{dim['id']}",
                question_text=(
                    f"You are evaluating the `{dim['name']}` dimension for this project. "
                    "Rank these levels from most preferred to least preferred from your stakeholder perspective."
                ),
                question_options=options,
                num_selections=len(options),
            )
        )
        questions.append(
            QuestionFreeText(
                question_name=f"reason_{dim['id']}",
                question_text=(
                    f"Explain your ranking for the `{dim['name']}` dimension. "
                    "Mention the most important tradeoffs, objections, or missing details."
                ),
            )
        )
    survey = Survey(questions, name="zwicky_dimension_level_evaluation")
    jobs = Jobs(survey=survey, agents=agents)

    agent_base = edsl_dir / "agent_list.ep"
    scenario_base = edsl_dir / "scenario_list.ep"
    survey_base = edsl_dir / "survey.ep"
    jobs_base = edsl_dir / "jobs.ep"
    with redirect_stdout(StringIO()):
        agent_save = agents.git.save(str(agent_base), message="Create stakeholder agent list")
        scenario_save = scenarios.git.save(str(scenario_base), message="Create dimension scenario list")
        survey_save = survey.git.save(str(survey_base), message="Create stakeholder ranking survey")
        jobs_save = jobs.git.save(str(jobs_base), message="Create stakeholder ranking jobs")

    manifest = {
        "agent_list": agent_save["path"],
        "scenario_list": scenario_save["path"],
        "survey": survey_save["path"],
        "jobs": jobs_save["path"],
        "stakeholders": len(stakeholders),
        "dimensions": len(dimensions),
        "questions": len(questions),
        "next_steps": [
            "Review stakeholders with `zwicky stakeholders list --human`.",
            "If a stakeholder misses important detail, remove and re-add it with a better description.",
            "Run the saved EDSL jobs package in your EDSL workflow.",
            "Use the reasons to revise levels, add missing stakeholders, or inform downstream recommendations.",
        ],
        "save_format": "edsl_git_ep",
    }
    write_json(edsl_dir / "manifest.json", manifest)
    visualization = render_stakeholder_perspectives(store, "stakeholder-perspectives.html")
    return {**manifest, "manifest": str(edsl_dir / "manifest.json"), "visualization": visualization["path"]}


def run_edsl_flow(store: Store, model: str | None = None) -> dict[str, Any]:
    try:
        from edsl import Results
    except ImportError as exc:
        raise ZwickyError("EDSL is not installed; install edsl to run stakeholder evaluation") from exc

    load_dotenv(store.workspace_path / ".env")
    edsl_dir = store.edsl_path
    jobs_path = edsl_dir / "jobs.ep"
    if not jobs_path.exists():
        raise ZwickyError("Build EDSL artifacts first with `zwicky edsl build`")

    results_path = edsl_dir / "results.ep"
    if results_path.exists():
        results_path.unlink()
    cmd = [
        "edsl",
        "run",
        str(jobs_path),
        "--output",
        str(results_path),
        "--no_progress",
        "--remote_inference_description",
        f"zwicky stakeholder evaluation: {store.project().get('name', store.workspace_path.name)}",
        "--results_description",
        f"zwicky stakeholder results: {store.project().get('name', store.workspace_path.name)}",
    ]
    if model:
        cmd.extend(["--model", model])
    completed = subprocess.run(
        cmd,
        cwd=store.workspace_path,
        env=os.environ.copy(),
        text=True,
        capture_output=True,
    )
    if completed.returncode != 0:
        message = completed.stderr.strip() or completed.stdout.strip() or "EDSL CLI run failed"
        raise ZwickyError(message)
    try:
        results = Results.git.load(results_path)
    except Exception as exc:
        raise ZwickyError(
            f"EDSL CLI completed but results could not be loaded from {results_path}: {exc}"
        ) from exc

    summary = render_edsl_results_summary(store, results, "stakeholder-results.html")
    manifest = read_json(edsl_dir / "manifest.json", {})
    manifest.update(
        {
            "results": str(results_path),
            "results_summary": summary["path"],
            "result_rows": len(results),
            "run_model": model or "edsl default",
            "run_command": " ".join(cmd),
        }
    )
    write_json(edsl_dir / "manifest.json", manifest)
    return {
        "results": str(results_path),
        "results_summary": summary["path"],
        "result_rows": len(results),
        "run_model": model or "edsl default",
    }


def report_edsl_results(store: Store, path: str | Path = "stakeholder-results.html") -> dict[str, Any]:
    try:
        from edsl import Results
    except ImportError as exc:
        raise ZwickyError("EDSL is not installed; install edsl to report stakeholder evaluation") from exc

    results_path = store.edsl_path / "results.ep"
    if not results_path.exists():
        raise ZwickyError("No EDSL results found; run `zwicky edsl run` first")
    results = Results.git.load(results_path)
    return render_edsl_results_summary(store, results, path)


def load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def render_edsl_results_summary(store: Store, results: Any, path: str | Path) -> dict[str, Any]:
    output_path = report_output_path(store, path)
    rows = results.to_dicts()
    project = store.project()
    dimensions = store.dimensions()

    def ordered_levels(row: dict[str, Any], dim: dict[str, Any]) -> list[str]:
        options = row.get(f"rank_{dim['id']}_question_options") or [value["name"] for value in dim["values"]]
        ranking = row.get(f"rank_{dim['id']}") or []
        labels: list[str] = []
        for item in ranking:
            try:
                labels.append(str(options[int(item)]))
            except (IndexError, TypeError, ValueError):
                labels.append(str(item))
        return labels

    def ranking_html(row: dict[str, Any], dim: dict[str, Any]) -> str:
        labels = ordered_levels(row, dim)
        if not labels:
            return '<p class="empty">No ranking returned.</p>'
        return '<p class="preference-line">' + ' <span>&gt;</span> '.join(esc(label) for label in labels) + "</p>"

    def aggregate_ranking(dim: dict[str, Any]) -> list[tuple[str, int]]:
        levels = [value["name"] for value in dim["values"]]
        scores = {level: 0 for level in levels}
        n = len(levels)
        for row in rows:
            labels = ordered_levels(row, dim)
            for rank, label in enumerate(labels):
                scores[label] = scores.get(label, 0) + max(n - rank, 0)
        return sorted(scores.items(), key=lambda item: (-item[1], item[0]))

    matrix_header = "".join(f"<th>{esc(dim['name'])}</th>" for dim in dimensions)
    matrix_rows = "\n".join(
        "<tr>"
        f"<th>{esc(row.get('stakeholder_name') or row.get('agent_name') or 'Stakeholder')}</th>"
        + "".join(
            "<td>"
            + " <span class=\"pref-symbol\">&gt;</span> ".join(esc(label) for label in ordered_levels(row, dim))
            + "</td>"
            for dim in dimensions
        )
        + "</tr>"
        for row in rows
    ) or f'<tr><td colspan="{len(dimensions) + 1}">No result rows.</td></tr>'

    overall_sections = []
    for dim in dimensions:
        aggregate = aggregate_ranking(dim)
        max_score = max((score for _, score in aggregate), default=0)
        overall_line = " <span class=\"pref-symbol\">&gt;</span> ".join(esc(label) for label, _ in aggregate)
        score_rows = ""
        for label, score in aggregate:
            pct = int((score / max_score) * 100) if max_score else 0
            first_count = sum(1 for row in rows if (ordered_levels(row, dim) or [None])[0] == label)
            score_rows += (
                "<div class=\"score-row\">"
                f"<div class=\"score-label\"><strong>{esc(label)}</strong><span>{score} pts; {first_count} first-choice</span></div>"
                f"<div class=\"score-track\"><div class=\"score-fill\" style=\"width:{pct}%\"></div></div>"
                "</div>"
            )
        score_content = score_rows or '<p class="empty">No rankings.</p>'
        overall_sections.append(
            "<section class=\"card\">"
            f"<h3>{esc(dim['name'])}</h3>"
            f"<p class=\"overall-line\">{overall_line}</p>"
            f"{score_content}"
            "</section>"
        )

    first_choice_sections = []
    for dim in dimensions:
        counts: dict[str, int] = {}
        for row in rows:
            labels = ordered_levels(row, dim)
            if labels:
                counts[labels[0]] = counts.get(labels[0], 0) + 1
        bars = "".join(
            "<div class=\"bar-row\">"
            f"<span>{esc(label)}</span>"
            f"<strong>{count}</strong>"
            "</div>"
            for label, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        ) or '<p class="empty">No first choices.</p>'
        first_choice_sections.append(f"<section class=\"card\"><h3>{esc(dim['name'])}</h3>{bars}</section>")

    stakeholder_sections = []
    for row in rows:
        stakeholder_name = row.get("stakeholder_name") or row.get("agent_name") or "Stakeholder"
        dimension_sections = []
        for dim in dimensions:
            comment = row.get(f"rank_{dim['id']}_comment")
            reason = row.get(f"reason_{dim['id']}")
            dimension_sections.append(
                "<section class=\"dimension-card\">"
                f"<h3>{esc(dim['name'])}</h3>"
                f"{ranking_html(row, dim)}"
                + (f"<p class=\"comment\"><strong>Short rationale:</strong> {esc(comment)}</p>" if comment else "")
                + (f"<details><summary>Full reasoning</summary><p>{esc(reason).replace(chr(10), '<br>')}</p></details>" if reason else "")
                + "</section>"
            )
        stakeholder_sections.append(
            "<section class=\"stakeholder-card\">"
            f"<h2>{esc(stakeholder_name)}</h2>"
            f"<p class=\"meta\">{esc(row.get('stakeholder_kind', 'stakeholder'))}</p>"
            f"<p>{esc(row.get('stakeholder_description', ''))}</p>"
            "<div class=\"dimension-grid\">"
            + "\n".join(dimension_sections)
            + "</div></section>"
        )

    document = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{esc(project.get('name', 'Stakeholder Results'))}</title>
  <style>
    :root {{ --bg:#fafaf9; --fg:#1a1a1a; --muted:#666666; --border:#e0e0e0; --ep-green:#428a5f; --ep-green-light:#f0f7f2; --card-bg:#ffffff; --shadow:0 1px 3px rgba(0,0,0,0.08),0 1px 2px rgba(0,0,0,0.04); }}
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; background: var(--bg); color: var(--fg); font: 14px/1.6 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif; }}
    body::before {{ content: "Expected Parrot"; display: block; background: var(--ep-green); color: #fff; font-family: Georgia, "Times New Roman", serif; font-size: 0.95rem; font-weight: 600; padding: 0.6rem 1.5rem; letter-spacing: 0.02em; }}
    main {{ max-width: 1200px; margin: 0 auto; padding: 3rem 1.5rem 3.5rem; }}
    header {{ text-align: center; margin-bottom: 3rem; padding-bottom: 2rem; border-bottom: 1px solid var(--border); }}
    h1, h2, h3 {{ font-family: Georgia, "Times New Roman", serif; line-height: 1.25; }}
    h1 {{ margin: 0 0 0.75rem; font-size: 2.25rem; }}
    h2 {{ margin: 2rem 0 1rem; font-size: 1.35rem; color: var(--ep-green); border-bottom: 1px solid var(--border); padding-bottom: 0.45rem; }}
    h3 {{ margin: 0 0 0.5rem; font-size: 1.05rem; }}
    table {{ width: 100%; border-collapse: collapse; background: var(--card-bg); border: 1px solid var(--border); box-shadow: var(--shadow); }}
    th, td {{ border-top: 1px solid var(--border); padding: 0.6rem 0.75rem; text-align: left; vertical-align: top; }}
    th {{ background: var(--ep-green); color: #fff; font-size: 0.78rem; text-transform: uppercase; letter-spacing: 0.05em; }}
    td {{ overflow-wrap: anywhere; }}
    details {{ margin-top: 10px; }}
    summary {{ cursor: pointer; font-weight: 650; }}
    .grid, .dimension-grid {{ display: grid; gap: 14px; }}
    .grid {{ grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); }}
    .dimension-grid {{ grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); }}
    .card, .stakeholder-card, .dimension-card {{ background: var(--card-bg); border: 1px solid var(--border); border-radius: 8px; padding: 1.25rem; box-shadow: var(--shadow); }}
    .stakeholder-card {{ margin-top: 18px; }}
    .dimension-card {{ background: #fff; }}
    .meta, .empty {{ color: var(--muted); }}
    .comment {{ border-left: 4px solid var(--ep-green); margin: 12px 0 0; padding-left: 10px; background: var(--ep-green-light); }}
    .preference-line, .overall-line {{ font-weight: 650; margin: 0; }}
    .pref-symbol {{ color: var(--muted); font-weight: 750; padding: 0 4px; }}
    .bar-row {{ align-items: center; border-top: 1px solid var(--border); display: flex; justify-content: space-between; gap: 16px; padding: 8px 0; }}
    .score-row {{ border-top: 1px solid var(--border); padding: 10px 0 2px; }}
    .score-label {{ align-items: baseline; display: flex; justify-content: space-between; gap: 12px; }}
    .score-label span {{ color: var(--muted); font-size: 12px; white-space: nowrap; }}
    .score-track {{ background: #e7e5e4; border-radius: 999px; height: 8px; margin-top: 6px; overflow: hidden; }}
    .score-fill {{ background: var(--ep-green); height: 100%; }}
  </style>
</head>
<body>
<main>
  <header>
    <h1>Stakeholder Ranking Results</h1>
    <p class="meta">{esc(project.get('problem', 'No decision question recorded.'))}</p>
  </header>
  <p>This report summarizes how each registered stakeholder ranked the levels inside each design dimension. Rankings are perspective evidence, not automatic decisions. The rationales are useful for finding missing detail, conflicts between stakeholders, and places where the stakeholder agent should be redesigned.</p>

  <section>
    <h2>Overall Ranking</h2>
    <p class="meta">Aggregate rankings use a simple Borda-style score within each dimension: first place receives more points than second place, and so on. Treat this as a directional summary of stakeholder perspectives.</p>
    <div class="grid">{''.join(overall_sections)}</div>
  </section>

  <section>
    <h2>Ranking Matrix</h2>
    <table>
      <thead><tr><th>Stakeholder</th>{matrix_header}</tr></thead>
      <tbody>{matrix_rows}</tbody>
    </table>
  </section>

  <section>
    <h2>First-Choice Summary</h2>
    <div class="grid">{''.join(first_choice_sections)}</div>
  </section>

  <section>
    <h2>Stakeholder Detail</h2>
    {''.join(stakeholder_sections) or '<p class="empty">No stakeholder results available.</p>'}
  </section>
</main>
</body>
</html>
"""
    output_path.write_text(document, encoding="utf-8")
    return {"path": str(output_path), "format": "stakeholder-results", "rows": len(rows)}


def value_name_map(dimensions: list[dict[str, Any]]) -> dict[str, str]:
    return {
        value["id"]: f"{dim['name']}: {value['name']}"
        for dim in dimensions
        for value in dim["values"]
    }


def report_output_path(store: Store, path: str | Path) -> Path:
    output_path = Path(path)
    if not output_path.is_absolute():
        output_path = store.workspace_path / output_path
    output_path.parent.mkdir(parents=True, exist_ok=True)
    return output_path


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def concept_name(index: int, cfg: dict[str, Any], labels: dict[str, str]) -> str:
    values = [labels.get(value_id, value_id).split(": ", 1)[-1] for value_id in cfg["values"]]
    if len(values) >= 2:
        return f"Concept {index}: {values[0].title()} + {values[1].title()}"
    if values:
        return f"Concept {index}: {values[0].title()}"
    return f"Concept {index}"


def render_html_report(store: Store, path: str | Path) -> dict[str, Any]:
    project = store.project()
    dimensions = store.dimensions()
    cca_rows = store.cca()
    configs = store.configs()
    stats = config_stats(store)
    labels = value_name_map(dimensions)
    promising = [cfg for cfg in configs if cfg.get("promising")]
    output_path = report_output_path(store, path)

    def value_list(items: list[str]) -> str:
        return "\n".join(f"<li>{esc(labels.get(item, item))}</li>" for item in items)

    lead = promising[0] if promising else None
    lead_name = concept_name(1, lead, labels) if lead else "No lead concept selected yet"
    incompatible_rows = [row for row in cca_rows if row["verdict"] == "incompatible"]
    tension_rows = [row for row in cca_rows if row["verdict"] == "tension"]
    stakeholder_note = (
        "Stakeholder ranking results are available as a supporting exhibit. Interpret them as modeled perspective evidence, not as final customer research."
        if (store.edsl_path / "results.ep").exists()
        else "No stakeholder ranking results are recorded yet. Add modeled stakeholder perspectives when the recommendation needs another lens."
    )

    stats_cards = "\n".join(
        "<section class=\"metric\">"
        f"<strong>{esc(value)}</strong>"
        f"<span>{esc(key.replace('_', ' ').title())}</span>"
        "</section>"
        for key, value in stats.items()
    )
    dimension_sections = "\n".join(
        "<section class=\"card\">"
        f"<h3>{esc(dim['name'])}</h3>"
        "<ul>"
        + "\n".join(f"<li>{esc(value['name'])}</li>" for value in dim["values"])
        + "</ul></section>"
        for dim in dimensions
    )
    elimination_items = "\n".join(
        "<li>"
        f"<strong>{esc(labels.get(row['a'], row['a']))} + {esc(labels.get(row['b'], row['b']))}</strong>"
        f"<span>{esc(row.get('reason', ''))}</span>"
        "</li>"
        for row in incompatible_rows
    ) or "<li><strong>No hard eliminations recorded.</strong><span>The analysis has not ruled out any value pair as internally inconsistent.</span></li>"
    tension_items = "\n".join(
        "<li>"
        f"<strong>{esc(labels.get(row['a'], row['a']))} + {esc(labels.get(row['b'], row['b']))}</strong>"
        f"<span>{esc(row.get('reason', ''))}</span>"
        "</li>"
        for row in tension_rows
    ) or "<li><strong>No soft tensions recorded.</strong><span>No surviving pair has been marked as requiring mitigation.</span></li>"
    config_sections = "\n".join(
        "<section class=\"card\">"
        f"<h3>{esc(concept_name(index, cfg, labels))}</h3>"
        f"<p class=\"meta\">Audit ID: <code>{esc(cfg['id'])}</code></p>"
        f"<ul>{value_list(cfg['values'])}</ul>"
        + (
            "<details><summary>Tensions</summary><ul>"
            + "\n".join(
                f"<li>{esc(labels.get(row['a'], row['a']))} + {esc(labels.get(row['b'], row['b']))}: {esc(row.get('reason', ''))}</li>"
                for row in cfg.get("tensions", [])
            )
            + "</ul></details>"
            if cfg.get("tensions")
            else "<p class=\"meta\">No recorded tensions.</p>"
        )
        + "</section>"
        for index, cfg in enumerate(promising, start=1)
    )
    if not config_sections:
        config_sections = '<p class="empty">No promoted configurations yet.</p>'

    document = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{esc(project.get('name', 'Analysis Report'))}</title>
  <style>
    :root {{
      color-scheme: light;
      --ink: #1a1a1a;
      --muted: #666666;
      --line: #e0e0e0;
      --paper: #ffffff;
      --soft: #fafaf9;
      --brand: #428a5f;
      --accent: #428a5f;
      --accent-light: #f0f7f2;
      --shadow: 0 1px 3px rgba(0,0,0,0.08), 0 1px 2px rgba(0,0,0,0.04);
      --bad: #922b21;
      --warn: #9a6700;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: var(--soft);
      color: var(--ink);
      font: 15px/1.65 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
    }}
    .brand-bar {{
      background: var(--brand);
      color: white;
      font-family: Georgia, "Times New Roman", serif;
      font-weight: 700;
      letter-spacing: 0.02em;
      padding: 0.6rem 1.5rem;
    }}
    main {{
      max-width: 1040px;
      margin: 0 auto;
      padding: 3rem 1.5rem 3.5rem;
    }}
    header {{
      text-align: center;
      border-bottom: 1px solid var(--line);
      margin-bottom: 3rem;
      padding-bottom: 2rem;
    }}
    h1, h2, h3 {{ font-family: Georgia, "Times New Roman", serif; line-height: 1.25; }}
    h1 {{ margin: 0 0 0.75rem; font-size: 2.25rem; }}
    h2 {{ margin-top: 2.25rem; font-size: 1.35rem; color: var(--accent); border-bottom: 1px solid var(--line); padding-bottom: 0.45rem; }}
    h3 {{ margin: 0 0 0.5rem; font-size: 1.05rem; }}
    code {{ background: #f5f5f4; padding: 0.2em 0.4em; border-radius: 4px; }}
    .summary {{
      background: var(--paper);
      border: 1px solid var(--line);
      border-left: 4px solid var(--brand);
      border-radius: 8px;
      box-shadow: var(--shadow);
      padding: 1.5rem;
      margin-bottom: 2rem;
    }}
    .summary h2 {{ margin-top: 0; }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
      gap: 14px;
    }}
    .metrics {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(130px, 1fr));
      gap: 10px;
    }}
    .metric {{
      background: var(--paper);
      border: 1px solid var(--line);
      border-radius: 8px;
      box-shadow: var(--shadow);
      padding: 1rem;
    }}
    .metric strong {{ display: block; font-size: 24px; }}
    .metric span {{ color: var(--muted); font-size: 13px; }}
    .card {{
      background: var(--paper);
      border: 1px solid var(--line);
      border-radius: 8px;
      box-shadow: var(--shadow);
      padding: 1.25rem;
    }}
    .meta {{ color: var(--muted); margin: 0 0 12px; }}
    .empty {{ color: var(--muted); }}
    .judgment-list {{
      list-style: none;
      margin: 0;
      padding: 0;
    }}
    .judgment-list li {{
      background: var(--paper);
      border: 1px solid var(--line);
      border-radius: 8px;
      box-shadow: var(--shadow);
      margin-bottom: 10px;
      padding: 1rem;
    }}
    .judgment-list strong {{ display: block; margin-bottom: 4px; }}
    .judgment-list span {{ color: var(--muted); }}
    footer {{
      border-top: 1px solid var(--line);
      color: var(--muted);
      margin-top: 42px;
      padding-top: 18px;
    }}
  </style>
</head>
<body>
<div class="brand-bar">Expected Parrot</div>
<main>
  <header>
    <h1>{esc(project.get('name', 'Analysis Report'))}</h1>
    <p class="meta">{esc(project.get('problem', 'No decision question recorded.'))}</p>
  </header>

  <section class="summary">
    <h2>Executive Summary</h2>
    <p>The analysis recommends <strong>{esc(lead_name)}</strong> as the lead concept for the next validation cycle.</p>
    <p>This is not a final answer. It is the strongest promoted configuration produced by a structured design-space exploration that made the major choices explicit, removed internally inconsistent combinations, and preserved tensions for validation.</p>
  </section>

  <section>
    <h2>Decision Context</h2>
    <p>The decision question was: <strong>{esc(project.get('problem', 'No decision question recorded.'))}</strong></p>
    <p>The purpose was to avoid jumping directly to one favored idea. Instead, the work mapped the possible design space, tested whether choices could coherently coexist, and promoted a small set of concepts for discussion, research, and prototyping.</p>
  </section>

  <section>
    <h2>Methodology</h2>
    <p>Morphological analysis breaks a complex product or strategy question into dimensions: the main axes of choice. Each dimension has alternative values, and a configuration chooses one value from each dimension.</p>
    <p>The central discipline is cross-consistency assessment. The analysis asks whether pairs of choices can coexist in the same coherent concept. Hard contradictions are eliminated; softer tensions remain visible as design risks to manage.</p>
  </section>

  <section>
    <h2>Analysis At A Glance</h2>
    <div class="metrics">{stats_cards}</div>
  </section>

  <section>
    <h2>Recommended Concepts</h2>
    <div class="grid">{config_sections}</div>
  </section>

  <section>
    <h2>Design Space Considered</h2>
    <p>The dimensions below define the range of choices considered. A coherent concept selects one value from each dimension.</p>
    <div class="grid">{dimension_sections}</div>
  </section>

  <section>
    <h2>Eliminated Combinations</h2>
    <p>These combinations were removed because they were judged internally inconsistent.</p>
    <ul class="judgment-list">{elimination_items}</ul>
  </section>

  <section>
    <h2>Tensions To Manage</h2>
    <p>These combinations can work, but they should be treated as design risks that need mitigation, sequencing, or clearer evidence.</p>
    <ul class="judgment-list">{tension_items}</ul>
  </section>

  <section>
    <h2>Stakeholder Perspective Evidence</h2>
    <p>{esc(stakeholder_note)}</p>
  </section>

  <section>
    <h2>Validation Plan</h2>
    <p>Use the promoted configurations as candidates for research, prototyping, scoring, or simulation. Validate desirability with target users, feasibility with internal teams, and strategic fit with the decision-makers who will own the result.</p>
  </section>

  <footer>
    <p>Prepared with Expected Parrot. Configuration IDs and compatibility judgments are retained as an audit trail, but recommendations should be judged by their rationale and validation evidence.</p>
  </footer>
</main>
</body>
</html>
"""
    output_path.write_text(document, encoding="utf-8")
    return {"path": str(output_path), "format": "html", "promising": len(promising), "stats": stats}


def render_stakeholder_perspectives(store: Store, path: str | Path) -> dict[str, Any]:
    project = store.project()
    stakeholders = store.stakeholders()
    dimensions = store.dimensions()
    output_path = report_output_path(store, path)
    stakeholder_cards = "\n".join(
        "<section class=\"card\">"
        f"<h3>{esc(stakeholder['name'])}</h3>"
        f"<p class=\"meta\">{esc(stakeholder.get('kind', 'stakeholder'))}</p>"
        f"<p>{esc(stakeholder['description'])}</p>"
        "</section>"
        for stakeholder in stakeholders
    ) or '<p class="empty">No stakeholders registered yet.</p>'
    dimension_rows = "\n".join(
        "<tr>"
        f"<td>{esc(dim['name'])}</td>"
        f"<td>{esc(', '.join(value['name'] for value in dim['values']))}</td>"
        f"<td>Ranking and rationale pending EDSL run.</td>"
        "</tr>"
        for dim in dimensions
    ) or '<tr><td colspan="3">No dimensions registered yet.</td></tr>'
    document = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{esc(project.get('name', 'Stakeholder Perspectives'))}</title>
  <style>
    :root {{ --bg:#fafaf9; --fg:#1a1a1a; --muted:#666666; --border:#e0e0e0; --ep-green:#428a5f; --card-bg:#ffffff; --shadow:0 1px 3px rgba(0,0,0,0.08),0 1px 2px rgba(0,0,0,0.04); }}
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; background: var(--bg); color: var(--fg); font: 15px/1.65 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif; }}
    body::before {{ content: "Expected Parrot"; display: block; background: var(--ep-green); color: #fff; font-family: Georgia, "Times New Roman", serif; font-size: 0.95rem; font-weight: 600; padding: 0.6rem 1.5rem; letter-spacing: 0.02em; }}
    main {{ max-width: 1040px; margin: 0 auto; padding: 3rem 1.5rem 3.5rem; }}
    header {{ text-align: center; border-bottom: 1px solid var(--border); margin-bottom: 3rem; padding-bottom: 2rem; }}
    h1, h2, h3 {{ font-family: Georgia, "Times New Roman", serif; line-height: 1.25; }}
    h1 {{ margin: 0 0 0.75rem; font-size: 2.25rem; }}
    h2 {{ margin-top: 2.25rem; font-size: 1.35rem; color: var(--ep-green); border-bottom: 1px solid var(--border); padding-bottom: 0.45rem; }}
    h3 {{ margin: 0 0 0.5rem; font-size: 1.05rem; }}
    code {{ background: #f5f5f4; padding: 0.2em 0.4em; border-radius: 4px; }}
    table {{ width: 100%; border-collapse: collapse; background: var(--card-bg); border: 1px solid var(--border); box-shadow: var(--shadow); }}
    th, td {{ border-top: 1px solid var(--border); padding: 0.65rem 0.75rem; text-align: left; vertical-align: top; }}
    th {{ background: var(--ep-green); color: #fff; font-size: 0.78rem; text-transform: uppercase; letter-spacing: 0.05em; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 14px; }}
    .card {{ background: var(--card-bg); border: 1px solid var(--border); border-radius: 8px; box-shadow: var(--shadow); padding: 1.25rem; }}
    .meta, .empty {{ color: var(--muted); }}
  </style>
</head>
<body>
<main>
  <header>
    <h1>Stakeholder Perspective Evaluation</h1>
    <p class="meta">{esc(project.get('problem', 'No decision question recorded.'))}</p>
  </header>
  <section>
    <h2>Purpose</h2>
    <p>This view is a scaffold for evaluating each dimension's levels from the perspective of registered stakeholders. The EDSL artifacts saved under <code>.zwicky/edsl/</code> define the agents, scenarios, and survey needed to collect rank-order preferences and reasons.</p>
  </section>
  <section>
    <h2>Registered Stakeholders</h2>
    <div class="grid">{stakeholder_cards}</div>
  </section>
  <section>
    <h2>Dimension Ranking Tasks</h2>
    <table>
      <thead><tr><th>Dimension</th><th>Levels</th><th>Status</th></tr></thead>
      <tbody>{dimension_rows}</tbody>
    </table>
  </section>
  <section>
    <h2>How To Use The Results</h2>
    <p>Use stakeholder rankings as perspective evidence, not as automatic decisions. Reasons are especially important: they reveal missing detail, conflicting assumptions, and places where the stakeholder agent should be redesigned before conclusions are drawn.</p>
  </section>
</main>
</body>
</html>
"""
    output_path.write_text(document, encoding="utf-8")
    return {"path": str(output_path), "format": "stakeholder-perspectives", "stakeholders": len(stakeholders)}


def render_memo_report(store: Store, path: str | Path) -> dict[str, Any]:
    project = store.project()
    dimensions = store.dimensions()
    cca_rows = store.cca()
    configs = store.configs()
    stats = config_stats(store)
    labels = value_name_map(dimensions)
    stakeholders = store.stakeholders()
    stakeholder_lines = "\n".join(
        f"- **{stakeholder['name']}** ({stakeholder.get('kind', 'stakeholder')}): {stakeholder['description']}"
        for stakeholder in stakeholders
    ) or "- No stakeholder perspectives registered."
    stakeholder_results_note = (
        "A stakeholder ranking report is available if `stakeholder-results.html` or a custom `zwicky edsl report` output has been generated."
        if (store.edsl_path / "results.ep").exists()
        else "No stakeholder ranking results are recorded yet. Run `zwicky edsl build`, `zwicky edsl run`, and `zwicky edsl report` to add this evidence."
    )
    promising = [cfg for cfg in configs if cfg.get("promising")]
    output_path = report_output_path(store, path)

    lead = promising[0] if promising else None
    lead_name = concept_name(1, lead, labels) if lead else "[Select a lead concept]"
    concept_sections: list[str] = []
    for index, cfg in enumerate(promising, start=1):
        name = concept_name(index, cfg, labels)
        values = "\n".join(f"- {labels.get(value_id, value_id)}" for value_id in cfg["values"])
        tensions = cfg.get("tensions", [])
        if tensions:
            tension_lines = "\n".join(
                f"- {labels.get(row['a'], row['a'])} + {labels.get(row['b'], row['b'])}: {row.get('reason', '')}"
                for row in tensions
            )
        else:
            tension_lines = "- No recorded tensions."
        concept_sections.append(
            f"### {name}\n\n"
            f"Audit ID: `{cfg['id']}`\n\n"
            f"Configuration:\n{values}\n\n"
            "Why it is worth considering:\n"
            "- [Add decision-maker rationale: user value, strategic fit, speed to test, novelty, or commercial potential.]\n\n"
            f"Risks and mitigations:\n{tension_lines}\n"
        )

    if not concept_sections:
        concept_sections.append(
            "### [No promoted configurations yet]\n\n"
            "Run `zwicky config promote <cfg_id>` before using this memo as a recommendation."
        )

    eliminated = [row for row in cca_rows if row["verdict"] == "incompatible"]
    tensions = [row for row in cca_rows if row["verdict"] == "tension"]
    elimination_lines = "\n".join(
        f"- {labels.get(row['a'], row['a'])} + {labels.get(row['b'], row['b'])}: {row.get('reason', '')}"
        for row in eliminated
    ) or "- No hard eliminations recorded."
    tension_lines = "\n".join(
        f"- {labels.get(row['a'], row['a'])} + {labels.get(row['b'], row['b'])}: {row.get('reason', '')}"
        for row in tensions
    ) or "- No soft tensions recorded."
    dimension_lines = "\n".join(
        f"- **{dim['name']}**: " + ", ".join(value["name"] for value in dim["values"])
        for dim in dimensions
    ) or "- No dimensions recorded."
    stats_lines = "\n".join(f"- {key.replace('_', ' ').title()}: {value}" for key, value in stats.items())

    document = f"""# {project.get('name', 'Decision Memo')}

## Recommendation

Recommend **{lead_name}** as the lead package for the next validation cycle.

This recommendation is not presented as a final answer. It is the most promising
coherent direction produced by a structured exploration of the design space. The
next step is to validate whether the concept is desirable, feasible, and worth
prioritizing relative to alternatives.

Rationale:
- [State the main reason this concept should lead.]
- [State the strongest tradeoff or risk.]
- [State what evidence would change the recommendation.]

## Decision Context

The decision question for this work was:

> {project.get('problem', 'No decision question recorded.')}

The purpose of the exercise was to avoid jumping directly to a single favorite
idea. Instead, the analysis made the major design choices explicit, explored how
those choices could combine, removed combinations that did not make internal
sense, and then selected coherent options for further evaluation.

## Methodology In Plain English

This memo uses morphological analysis, a structured method for exploring complex
design problems. The method starts by breaking the problem into dimensions: the
main choices that define possible solutions. Each dimension is then populated
with alternative values. For example, a product concept might vary by user
segment, interaction model, delivery channel, business model, or technical
mechanism.

The important step is cross-consistency assessment. Rather than scoring ideas
too early, the analysis asks whether pairs of choices can coexist in the same
coherent concept. Some pairs are compatible, some create manageable tensions,
and some are incompatible enough to remove from consideration. The remaining
configurations are not automatically good ideas; they are internally coherent
ideas that are worth discussing, testing, or comparing.

In this memo:

- **Eliminated combinations** are choices that were judged not to work together.
- **Tensions** are choices that can work together but need mitigation.
- **Recommended concepts** are coherent configurations selected for downstream evaluation.
- **Audit IDs** are retained only so the underlying analysis can be traced.

## Executive Interpretation

The analysis considered {stats["dimensions"]} dimensions with {stats["values"]}
total values. Before consistency pruning, these choices implied
{stats["total_possible"]} possible configurations. After removing combinations
with hard incompatibilities, {stats["surviving"]} configurations remained.
{stats["promising"]} configuration(s) were promoted as candidates for further
evaluation.

The promoted concepts should be read as structured hypotheses. They make the
assumptions visible, preserve the reasons certain combinations were ruled out,
and identify where follow-up validation should focus. The value of the memo is
not only the recommendation, but also the traceable reasoning behind it.

## Lead Package Rationale

The lead package should be justified in terms a decision-maker can act on:

- User value: [Add the main user benefit.]
- Strategic fit: [Add fit with company, product, or market direction.]
- Feasibility: [Add implementation or operational considerations.]
- Differentiation: [Add what makes the concept distinct.]
- Risk: [Add the main unresolved concern.]

## Recommended Concepts

{chr(10).join(concept_sections)}

## Design Space Considered

The dimensions below describe the range of choices considered. Each promoted
concept selects one value from each dimension.

{dimension_lines}

## Stakeholder Perspective Evidence

The analysis can be extended with modeled stakeholder perspectives: customers,
internal teams, market-facing teams, or other relevant groups. These stakeholder
agents should be treated as structured hypotheses about how different audiences
would rank the levels inside each dimension. They are not a substitute for real
customer research or internal expert review.

Modeled stakeholders:

{stakeholder_lines}

When ranking results are available, summarize them in the memo using plain
preference notation such as `fixed scope > subscription > success fee`. Include:

- the overall aggregate ranking for each dimension
- where stakeholders agree
- where stakeholders disagree
- the reasons behind the rankings
- how the rankings affected the recommendation
- what real-world validation is needed

{stakeholder_results_note}

## Eliminated Combinations

These combinations were removed because they were judged internally inconsistent:

{elimination_lines}

## Tensions To Manage

These combinations survived but should be treated as design risks:

{tension_lines}

Tensions should not automatically disqualify a concept. They identify where the
design needs clearer messaging, stronger operational support, sequencing,
guardrails, or additional evidence.

## Validation Plan

1. Test desirability with target users using concept descriptions or clickable prototypes.
2. Test feasibility with engineering, operations, legal, or policy reviewers as appropriate.
3. Define success metrics before comparing concepts.
4. Revisit compatibility judgments when new evidence changes what can coherently coexist.

## Open Questions

- Which assumption most affects the recommendation?
- Which user segment should be validated first?
- What would make the lead concept unacceptable?
- Which tension requires mitigation before prototyping?

## Audit Summary

{stats_lines}

Note: Configuration IDs are retained for auditability, but the client-facing narrative should use concept names and rationale rather than raw IDs.
"""
    output_path.write_text(document, encoding="utf-8")
    return {"path": str(output_path), "format": "memo", "promising": len(promising), "stats": stats}


def guide(store: Store) -> dict[str, Any]:
    project = store.project()
    dimensions = store.dimensions()
    configs = store.configs()
    samples = store.samples()
    stakeholders = store.stakeholders()
    utility_assessments = store.utility_assessments()
    if not project.get("problem"):
        phase = "define_problem"
        command = 'zwicky init <name> --problem "..."'
    elif len(dimensions) < 2:
        phase = "identify_dimensions"
        command = "zwicky dim add <name> --values a,b,c"
    elif any(not dim["values"] for dim in dimensions):
        phase = "assign_values"
        command = "zwicky value add <dim> <value>"
    elif cca_gaps(store):
        phase = "cross_consistency_assessment"
        command = 'zwicky cca set <valA> <valB> --verdict incompatible|tension|ok --reason "..."'
    elif not configs:
        phase = "generate_configurations"
        command = "zwicky config generate"
    elif len(configs) > 20 and not samples:
        phase = "create_sample"
        command = "zwicky sample create --method coverage --size 30 --seed 123"
    elif samples and stakeholders and not utility_assessments:
        phase = "evaluate_utility"
        command = f"zwicky utility build --sample {samples[-1]['id']}"
    elif not any(cfg.get("promising") for cfg in configs):
        phase = "select_promising"
        command = "zwicky config promote <cfg_id>"
    else:
        phase = "complete"
        command = "zwicky report memo --path memo.md"
    return {
        "phase": phase,
        "next_command": command,
        "method": method_brief(),
        "cli": cli_reference(),
        "interaction": interaction_guidance(),
        "report_writing": report_writing_guidance(),
        "guidance": guide_for_phase(phase),
        "stats": config_stats(store),
    }
