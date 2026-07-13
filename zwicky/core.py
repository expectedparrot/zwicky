from __future__ import annotations

import hashlib
import itertools
import json
import random
import re
import shutil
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


def stakeholder_agent_list(
    store: Store, stakeholders: list[dict[str, Any]], replicates: int = 1
) -> Any:
    try:
        from edsl import Agent, AgentList
    except ImportError as exc:
        raise ZwickyError("EDSL is not installed; install edsl to build utility assessments") from exc

    replicates = max(1, int(replicates))

    def _expand(base_agents: list[Any], key: str) -> list[Any]:
        """Return ``replicates`` independent draws of each base agent.

        Each draw gets a distinct name (and a ``draw`` trait so EDSL keeps the
        copies distinct) while leaving ``stakeholder_name`` unchanged, so
        downstream analysis pools the draws under one stakeholder for a
        within-segment consistency check.
        """
        if replicates == 1:
            return list(base_agents)
        expanded = []
        for draw in range(1, replicates + 1):
            for base in base_agents:
                clone = base.duplicate()
                clone.name = f"{base.name or key}__draw{draw}"
                clone.traits = {**base.traits, "draw": draw}
                expanded.append(clone)
        return expanded

    agents = []
    for stakeholder in stakeholders:
        agent_list_ref = stakeholder.get("agent_list")
        if agent_list_ref:
            source = store.root / agent_list_ref
            try:
                loaded = AgentList.git.load(source)
            except Exception as exc:
                raise ZwickyError(f"Could not load AgentList for stakeholder {stakeholder['id']}: {exc}") from exc
            agents.extend(_expand(list(loaded), stakeholder["id"]))
            continue
        base = Agent(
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
        agents.extend(_expand([base], stakeholder["id"]))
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
    replicates: int = 1,
) -> dict[str, Any]:
    if mode != "rate":
        raise ZwickyError("Only utility mode 'rate' is currently supported")
    if replicates < 1:
        raise ZwickyError("replicates must be at least 1")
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
    agents = stakeholder_agent_list(store, stakeholders, replicates=replicates)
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
        "replicates": replicates,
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
            "Run `zwicky report template` for report structure, then write the final report in the calling agent's study writeup directory.",
        ],
    }
    write_json(assessment_dir / "manifest.json", manifest)
    return {**manifest, "manifest": str(assessment_dir / "manifest.json")}


def ingest_utility_results(store: Store, assessment_ref: str, results_path: str | Path) -> dict[str, Any]:
    manifest = find_utility_assessment(store, assessment_ref)
    assessment_dir = utility_assessment_dir(store, manifest["id"])
    source = Path(results_path).expanduser()
    if not source.is_absolute():
        # Resolve relative to the caller's CWD (consistent with add_stakeholder's
        # --agent-list handling), not the project dir -- otherwise a path the user
        # typed relative to their shell gets the project dir prepended twice.
        source = Path.cwd() / source
    if not source.exists():
        # Fall back to the absolute results path the build step recorded in the
        # manifest, so a mistyped/omitted --results still ingests the default output.
        manifest_results = Path(manifest.get("results", ""))
        if manifest_results and manifest_results.exists():
            source = manifest_results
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
            "Run the saved EDSL jobs package directly from the calling agent's EDSL workflow.",
            "Use the reasons to revise levels, add missing stakeholders, or inform downstream recommendations.",
        ],
        "save_format": "edsl_git_ep",
    }
    write_json(edsl_dir / "manifest.json", manifest)
    return {**manifest, "manifest": str(edsl_dir / "manifest.json")}


def value_name_map(dimensions: list[dict[str, Any]]) -> dict[str, str]:
    return {
        value["id"]: f"{dim['name']}: {value['name']}"
        for dim in dimensions
        for value in dim["values"]
    }


def report_guidance(store: Store) -> dict[str, Any]:
    project = store.project()
    stats = config_stats(store)
    utility_assessments = store.utility_assessments()
    analyzed_utility = [
        assessment
        for assessment in utility_assessments
        if (utility_assessment_dir(store, assessment["id"]) / "analysis.json").exists()
    ]
    return {
        "purpose": "Guidance for a calling coding agent that will write the final report.",
        "zwicky_role": (
            "Zwicky records the morphology, consistency judgments, samples, utility assessment artifacts, "
            "and analysis summaries. It does not run EDSL jobs for the agent and does not write the final report."
        ),
        "target_file": "writeup/report.md",
        "study_layout": {
            "expected_context": "EP agent study directory under sessions/topic_<alias>/study_<letter>/",
            "report_assets": [
                "writeup/report.css",
                "writeup/report_header.tex",
                "writeup/fix-table-widths.lua",
                "writeup/tables/",
                "writeup/plots/",
                "writeup/numbers/",
            ],
            "report_rule": "Write the final narrative into the study writeup directory; do not ask Zwicky to generate a report file.",
        },
        "project": project,
        "stats": stats,
        "available_evidence": {
            "dimensions": bool(store.dimensions()),
            "cca": bool(store.cca()),
            "configs": bool(store.configs()),
            "samples": len(store.samples()),
            "stakeholders": len(store.stakeholders()),
            "utility_assessments": len(utility_assessments),
            "analyzed_utility_assessments": [assessment["id"] for assessment in analyzed_utility],
        },
        "recommended_sections": [
            "Summary",
            "Decision context",
            "Method in brief",
            "Design space",
            "Compatibility decisions",
            "Assessment design",
            "Stakeholder utility findings",
            "Recommended concepts",
            "Risks, tensions, and validation plan",
            "Appendix: audit trail",
        ],
        "writing_rules": [
            "Write for the decision-maker, not for the Zwicky CLI.",
            "Use concept names in prose; keep raw configuration IDs in tables or appendix text.",
            "Separate compatibility logic from utility evidence and final judgment.",
            "Explain why eliminated combinations were removed.",
            "Treat tensions as design risks with mitigations.",
            "If utility analysis exists, report top configurations, stakeholder disagreement, value-level patterns, and rationale themes.",
            "If utility analysis does not exist, describe the planned assessment rather than inventing findings.",
            "End with concrete validation steps and open questions.",
            "Use only ASCII in writeup/report.md unless the study already requires otherwise.",
        ],
        "useful_commands": [
            "zwicky -C <project-dir> status",
            "zwicky -C <project-dir> dim list",
            "zwicky -C <project-dir> cca list",
            "zwicky -C <project-dir> config list --promising",
            "zwicky -C <project-dir> sample list",
            "zwicky -C <project-dir> utility analyze <utility-id>",
            "zwicky -C <project-dir> report template",
        ],
    }


def report_template(store: Store) -> dict[str, Any]:
    project = store.project()
    stats = config_stats(store)
    labels = value_name_map(store.dimensions())
    promising = [cfg for cfg in store.configs() if cfg.get("promising")]
    samples = store.samples()
    utility_assessments = store.utility_assessments()
    analyzed = [
        assessment["id"]
        for assessment in utility_assessments
        if (utility_assessment_dir(store, assessment["id"]) / "analysis.json").exists()
    ]
    concept_lines = "\n".join(
        f"- Concept {index}: [name] (`{cfg['id']}`) - "
        + "; ".join(labels.get(value_id, value_id) for value_id in cfg["values"])
        for index, cfg in enumerate(promising, start=1)
    ) or "- [No promoted concepts yet. Use `zwicky config promote <cfg_id>` before final recommendation.]"
    sample_lines = "\n".join(
        f"- `{sample['id']}`: {sample['method']} sample, {sample['size']} configurations, "
        f"{sample['diagnostics'].get('value_coverage')} value coverage, "
        f"{sample['diagnostics'].get('pair_coverage')} pair coverage"
        for sample in samples
    ) or "- [No assessment sample yet.]"
    utility_lines = "\n".join(f"- `{assessment_id}`: see `.zwicky/utility/assessments/{assessment_id}/analysis.json`" for assessment_id in analyzed) or "- [No ingested utility analysis yet.]"
    template = f"""---
title: "{project.get('name', 'Feature Design Report')}"
date: [YYYY-MM-DD]
---

## Summary

[State the recommendation first. Name the lead concept, why it wins, and what should happen next.]

## Decision Context

Decision question:

> {project.get('problem', '[Decision question]')}

[Explain the product or feature design context, who the decision affects, and what kind of decision this report supports.]

## Method In Brief

This work used morphological analysis: the design problem was decomposed into dimensions, each dimension was given alternative values, and cross-consistency assessment removed combinations that could not coherently coexist.

Report the scale of the design space:

- Dimensions: {stats['dimensions']}
- Values: {stats['values']}
- Initial combinations: {stats['total_possible']}
- Feasible configurations after pruning: {stats['surviving']}
- Promoted configurations: {stats['promising']}

## Design Space

[Summarize the key dimensions and values. Explain why these dimensions matter for the decision.]

## Compatibility Decisions

[Summarize the most important incompatible pairs and tensions. Preserve the reason for each important elimination.]

## Assessment Design

Samples:

{sample_lines}

[Explain who or what evaluated the configurations. If EDSL stakeholder agents were used, describe how stakeholders were defined and what they were asked to do.]

## Stakeholder Utility Findings

Utility analyses:

{utility_lines}

[Summarize top-rated configurations, disagreement across stakeholders, value-level patterns, and the rationales behind high and low scores. Do not report unexplained averages without interpretation.]

## Recommended Concepts

{concept_lines}

[Give each promoted configuration a readable concept name. Explain why each is worth considering and what tradeoffs it carries.]

## Recommendation

[Recommend the lead concept or portfolio. Explain the basis for the recommendation: compatibility, utility evidence, strategic fit, feasibility, and validation needs.]

## Risks, Tensions, And Mitigations

[Turn surviving tensions into design risks. For each risk, state a mitigation or validation test.]

## Validation Plan

1. [Desirability test with target users or stakeholders.]
2. [Feasibility review with implementation owners.]
3. [Market, packaging, or operational validation.]
4. [Decision criteria for moving forward or revising the concept.]

## Open Questions

- [What evidence would change the recommendation?]
- [Which stakeholder view is least certain?]
- [Which compatibility judgment should be revisited?]

## Appendix: Audit Trail

[Include raw IDs, sample IDs, assessment IDs, and references to Zwicky artifacts only as needed for traceability.]
"""
    return {
        "target_file": "writeup/report.md",
        "template_format": "markdown",
        "instructions": [
            "The calling agent should write this content into the study's writeup/report.md.",
            "Do not ask Zwicky to write or render the report.",
            "Use the EP agent report-style and workflow-file-layout skills for final style, assets, and compilation.",
        ],
        "template": template,
        "guidance": report_guidance(store),
    }


def report_output_path(store: Store, path: str | Path) -> Path:
    output_path = Path(path)
    if not output_path.is_absolute():
        output_path = store.workspace_path / output_path
    output_path.parent.mkdir(parents=True, exist_ok=True)
    return output_path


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
        command = "zwicky report template"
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
