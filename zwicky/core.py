from __future__ import annotations

import hashlib
import itertools
import json
import math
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
MAX_MATERIALIZED_CONFIGS = 100_000
DEFAULT_UTILITY_AGENT_INSTRUCTION = (
    "Evaluate only the assigned questions for each product or feature configuration. "
    "Use the perspective, role, and expertise described in your traits. Consumer "
    "personas should judge preferences as consumers; domain experts should apply "
    "their professional knowledge to operational, technical, financial, or other "
    "specialist criteria. Use the full response scale and explain tradeoffs plainly."
)
DEFAULT_UTILITY_RATIONALE_QUESTION = (
    "Explain your {criterion} rating. Name the main drivers and tradeoffs."
)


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
        store.rules_path.touch()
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
    def rules_path(self) -> Path:
        return self.root / "rules.jsonl"

    @property
    def samples_path(self) -> Path:
        return self.root / "samples.jsonl"

    @property
    def stakeholders_path(self) -> Path:
        return self.root / "stakeholders.json"

    @property
    def criteria_path(self) -> Path:
        return self.root / "criteria.json"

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

    def rules(self) -> list[dict[str, Any]]:
        return read_jsonl(self.rules_path)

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

    def criteria(self) -> list[dict[str, Any]]:
        return read_json(self.criteria_path, {"criteria": []})["criteria"]

    def save_criteria(self, criteria: list[dict[str, Any]]) -> None:
        write_json(self.criteria_path, {"criteria": criteria})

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


def add_rule(store: Store, refs: list[str], reason: str = "") -> dict[str, Any]:
    dimensions = store.dimensions()
    values = [find_value(dimensions, ref) for ref in refs]
    value_ids = sorted({value["id"] for value in values})
    if len(value_ids) != len(refs):
        raise ZwickyError("Rule values must be distinct")
    if len(value_ids) < 3:
        raise ZwickyError("Multi-part rules require at least three values; use `cca set` for pairs")
    dim_ids = {value["dim_id"] for value in values}
    if len(dim_ids) != len(values):
        raise ZwickyError("A rule may contain at most one value from each dimension")
    digest = hashlib.sha1(json.dumps(value_ids, separators=(",", ":")).encode("utf-8")).hexdigest()
    rule = {
        "id": f"rule-{digest[:8]}",
        "values": value_ids,
        "verdict": "incompatible",
        "reason": reason,
    }
    existing = {item["id"]: item for item in store.rules()}
    if rule["id"] in existing:
        raise ZwickyError(f"Rule already exists: {rule['id']}")
    append_jsonl(store.rules_path, rule)
    return rule


def remove_rule(store: Store, rule_id: str) -> dict[str, Any]:
    rules = store.rules()
    matches = [rule for rule in rules if rule["id"] == rule_id]
    if not matches:
        raise ZwickyError(f"Unknown rule: {rule_id}")
    write_jsonl(store.rules_path, [rule for rule in rules if rule["id"] != rule_id])
    return matches[0]


def add_criterion(
    store: Store,
    name: str,
    question: str,
    direction: str = "maximize",
    weight: float = 1.0,
    evaluator_refs: list[str] | None = None,
) -> dict[str, Any]:
    if direction not in {"maximize", "minimize"}:
        raise ZwickyError("Criterion direction must be maximize or minimize")
    if weight <= 0:
        raise ZwickyError("Criterion weight must be positive")
    criteria = store.criteria()
    criterion_id = slugify(name).replace("-", "_")
    if any(item["id"] == criterion_id for item in criteria):
        raise ZwickyError(f"Criterion already exists: {criterion_id}")
    evaluator_ids = []
    if evaluator_refs:
        stakeholders = store.stakeholders()
        for ref in evaluator_refs:
            ref_id = slugify(ref)
            matches = [
                item for item in stakeholders
                if item["id"] == ref_id or item["name"] == ref
            ]
            if len(matches) != 1:
                raise ZwickyError(f"Unknown evaluator stakeholder: {ref}")
            if matches[0]["id"] not in evaluator_ids:
                evaluator_ids.append(matches[0]["id"])
    criterion = {
        "id": criterion_id,
        "name": name,
        "question": question,
        "direction": direction,
        "weight": float(weight),
    }
    if evaluator_ids:
        criterion["evaluators"] = evaluator_ids
    criteria.append(criterion)
    store.save_criteria(criteria)
    return criterion


def remove_criterion(store: Store, ref: str) -> dict[str, Any]:
    criterion_id = slugify(ref).replace("-", "_")
    matches = [item for item in store.criteria() if item["id"] == criterion_id or item["name"] == ref]
    if len(matches) != 1:
        raise ZwickyError(f"Unknown criterion: {ref}")
    removed = matches[0]
    store.save_criteria([item for item in store.criteria() if item["id"] != removed["id"]])
    return removed


def selected_criteria(store: Store, refs: list[str] | None) -> list[dict[str, Any]]:
    criteria = store.criteria()
    if not refs:
        return []
    selected = []
    for ref in refs:
        ref_id = slugify(ref).replace("-", "_")
        matches = [item for item in criteria if item["id"] == ref_id or item["name"] == ref]
        if len(matches) != 1:
            raise ZwickyError(f"Unknown criterion: {ref}")
        selected.append(matches[0])
    return selected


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


def incompatible_rule_sets(store: Store) -> list[frozenset[str]]:
    return [frozenset(rule["values"]) for rule in store.rules() if rule["verdict"] == "incompatible"]


def violates_constraints(
    value_ids: list[str], incompatible: set[str], rules: list[frozenset[str]]
) -> bool:
    selected = set(value_ids)
    return any(
        pair_key(left, right) in incompatible
        for left, right in itertools.combinations(value_ids, 2)
    ) or any(rule <= selected for rule in rules)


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
    rules = incompatible_rule_sets(store)

    def extend(index: int, chosen: list[str]) -> Any:
        if index == len(dimensions):
            yield make_config(chosen, tensions)
            return

        for value in dimensions[index]["values"]:
            value_id_ = value["id"]
            if violates_constraints(chosen + [value_id_], incompatible, rules):
                continue
            chosen.append(value_id_)
            yield from extend(index + 1, chosen)
            chosen.pop()

    yield from extend(0, [])


def generate_configs(
    store: Store, max_configs: int = MAX_MATERIALIZED_CONFIGS
) -> list[dict[str, Any]]:
    validate_config_inputs(store)
    if max_configs < 1 or max_configs > MAX_MATERIALIZED_CONFIGS:
        raise ZwickyError(
            f"max-configs must be between 1 and the safety cap {MAX_MATERIALIZED_CONFIGS:,}"
        )

    old_promising = {cfg["id"]: cfg.get("promising", False) for cfg in store.configs()}
    configs = []
    iterator = iter_feasible_configs(store)
    for cfg in itertools.islice(iterator, max_configs + 1):
        if len(configs) == max_configs:
            raise ZwickyError(
                f"Feasible universe exceeds the materialization limit of {max_configs:,} configurations; "
                "nothing was written. Use `sample create` to sample the implicit space, or raise "
                f"--max-configs only up to the hard safety cap of {MAX_MATERIALIZED_CONFIGS:,}."
            )
        cfg["promising"] = old_promising.get(cfg["id"], False)
        configs.append(cfg)
    store.save_configs(configs)
    return configs


def theoretical_config_count(dimensions: list[dict[str, Any]]) -> int:
    return math.prod(len(dimension["values"]) for dimension in dimensions) if dimensions else 0


def configuration_from_index(
    dimensions: list[dict[str, Any]],
    index: int,
    incompatible: set[str],
    tensions: dict[str, dict[str, Any]],
    rules: list[frozenset[str]] | None = None,
) -> dict[str, Any] | None:
    chosen: list[str] = []
    remaining = index
    for dimension in reversed(dimensions):
        remaining, value_index = divmod(remaining, len(dimension["values"]))
        chosen.append(dimension["values"][value_index]["id"])
    chosen.reverse()
    if violates_constraints(chosen, incompatible, rules or []):
        return None
    return make_config(chosen, tensions)


def implicit_feasible_candidates(
    store: Store,
    size: int,
    rng: random.Random,
    max_attempts: int | None = None,
    exclude_ids: set[str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Uniformly sample feasible configurations without enumerating the universe.

    Uniform Cartesian indices are drawn without replacement and rejected when
    their decoded configuration violates an incompatibility. Conditioning a
    uniform Cartesian draw on feasibility gives a uniform feasible draw.
    """
    if size < 1:
        raise ZwickyError("Implicit candidate size must be positive")
    dimensions = validate_config_inputs(store)
    total = theoretical_config_count(dimensions)
    attempts_limit = max_attempts or max(10_000, size * 1_000)
    if attempts_limit < size:
        raise ZwickyError("max-attempts must be at least the requested candidate size")
    incompatible = incompatible_pair_keys(store)
    tensions = tension_rows_by_pair(store)
    rules = incompatible_rule_sets(store)
    excluded = exclude_ids or set()
    selected: dict[str, dict[str, Any]] = {}
    attempts = 0
    seen_indices: set[int] = set()

    if total <= attempts_limit:
        indices = list(range(total))
        rng.shuffle(indices)
        index_iterator = iter(indices)
    else:
        def random_indices() -> Any:
            while len(seen_indices) < total:
                index = rng.randrange(total)
                if index not in seen_indices:
                    yield index
        index_iterator = random_indices()

    for index in index_iterator:
        if attempts >= attempts_limit or len(selected) >= size:
            break
        seen_indices.add(index)
        attempts += 1
        config = configuration_from_index(dimensions, index, incompatible, tensions, rules)
        if config is not None and config["id"] not in excluded:
            selected[config["id"]] = config

    exhausted = len(seen_indices) == total
    diagnostics = {
        "implicit_space": True,
        "theoretical_count": total,
        "attempts": attempts,
        "max_attempts": attempts_limit,
        "accepted": len(selected),
        "acceptance_rate": round(len(selected) / attempts, 6) if attempts else 0,
        "cartesian_space_exhausted": exhausted,
        "excluded_configurations": len(excluded),
    }
    if len(selected) < size and not exhausted:
        raise ZwickyError(
            f"Found only {len(selected):,} feasible unexcluded configurations after {attempts:,} "
            "uniform Cartesian attempts. Increase --max-attempts; the feasible region may be sparse."
        )
    return list(selected.values()), diagnostics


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
        "rules": len(store.rules()),
        "total_possible": total_possible if dimensions else 0,
        "surviving": len(configs),
        "surviving_scope": "materialized configurations only; this is not an implicit feasible-space count",
        "materialization_cap": MAX_MATERIALIZED_CONFIGS,
        "promising": sum(1 for cfg in configs if cfg.get("promising")),
        "samples": len(samples),
        "criteria": len(store.criteria()),
        "models": len(list((store.root / "models").glob("*/manifest.json"))) if (store.root / "models").exists() else 0,
        "utility_assessments": len(utility_assessments),
    }


def infer_configurations(
    store: Store, refs: list[str], max_configs: int = MAX_MATERIALIZED_CONFIGS
) -> dict[str, Any]:
    if max_configs < 1 or max_configs > MAX_MATERIALIZED_CONFIGS:
        raise ZwickyError(
            f"max-configs must be between 1 and the safety cap {MAX_MATERIALIZED_CONFIGS:,}"
        )
    dimensions = validate_config_inputs(store)
    selected_values = [find_value(dimensions, ref) for ref in refs]
    selected = [value["id"] for value in selected_values]
    if len({value["dim_id"] for value in selected_values}) != len(selected_values):
        raise ZwickyError("Inference input may select at most one value from each dimension")
    incompatible = incompatible_pair_keys(store)
    rules = incompatible_rule_sets(store)
    if violates_constraints(selected, incompatible, rules):
        return {
            "selected": selected,
            "feasible": False,
            "matching_configurations": 0,
            "count_exact": True,
            "value_coverage_complete": True,
            "max_configurations": max_configs,
            "compatible_values": {},
            "forced_values": {},
            "eliminated_values": {},
            "examples": [],
            "multi_part_rules": store.rules(),
        }

    selected_by_dim = {value["dim_id"]: value["id"] for value in selected_values}
    matches: list[dict[str, Any]] = []
    truncated = False
    for config in iter_feasible_configs(store):
        if set(selected) <= set(config["values"]):
            if len(matches) == max_configs:
                truncated = True
                break
            matches.append(config)
    observed = {value_id for config in matches for value_id in config["values"]}
    compatible: dict[str, list[str]] = {}
    eliminated: dict[str, list[str]] = {}
    forced: dict[str, str] = {}
    for dimension in dimensions:
        possible = [value["id"] for value in dimension["values"] if value["id"] in observed]
        impossible = [value["id"] for value in dimension["values"] if value["id"] not in observed]
        compatible[dimension["id"]] = possible
        eliminated[dimension["id"]] = impossible if not truncated else []
        if not truncated and len(possible) == 1:
            forced[dimension["id"]] = possible[0]
        elif dimension["id"] in selected_by_dim:
            forced[dimension["id"]] = selected_by_dim[dimension["id"]]
    return {
        "selected": selected,
        "feasible": bool(matches),
        "matching_configurations": len(matches),
        "count_exact": not truncated,
        "value_coverage_complete": not truncated,
        "max_configurations": max_configs,
        "compatible_values": compatible,
        "forced_values": forced,
        "eliminated_values": eliminated,
        "examples": matches[:10],
        "multi_part_rules": store.rules(),
    }


def model_diagnostics(store: Store, max_configs: int = MAX_MATERIALIZED_CONFIGS) -> dict[str, Any]:
    if max_configs < 1 or max_configs > MAX_MATERIALIZED_CONFIGS:
        raise ZwickyError(
            f"max-configs must be between 1 and the safety cap {MAX_MATERIALIZED_CONFIGS:,}"
        )
    dimensions = validate_config_inputs(store)
    if len(dimensions) < 2:
        raise ZwickyError("Add at least two dimensions before diagnosing the model")
    judgments = latest_cca(store.cca())
    incompatible = {key: row for key, row in judgments.items() if row["verdict"] == "incompatible"}
    total_blocks = len(dimensions) * (len(dimensions) - 1) // 2
    total_cells = sum(
        len(left["values"]) * len(right["values"])
        for left, right in itertools.combinations(dimensions, 2)
    )
    value_dim = {
        value["id"]: dimension["id"]
        for dimension in dimensions
        for value in dimension["values"]
    }
    connected_blocks = {
        tuple(sorted((value_dim[row["a"]], value_dim[row["b"]])))
        for row in incompatible.values()
    }
    adjacency = {dimension["id"]: set() for dimension in dimensions}
    for left, right in connected_blocks:
        adjacency[left].add(right)
        adjacency[right].add(left)

    activity = {value_id: 0 for value_id in value_dim}
    feasible_count = 0
    truncated = False
    for config in iter_feasible_configs(store):
        if feasible_count == max_configs:
            truncated = True
            break
        feasible_count += 1
        for value_id in config["values"]:
            activity[value_id] += 1
    theoretical = theoretical_config_count(dimensions)
    inactive = sorted(value_id for value_id, count in activity.items() if count == 0)
    return {
        "formal": {
            "dimensions": len(dimensions),
            "values": len(value_dim),
            "parameter_blocks": total_blocks,
            "cca_cells": total_cells,
            "incompatible_cells": len(incompatible),
            "connectivity_quotient": round(len(connected_blocks) / total_blocks, 6),
            "constraint_quotient": round(len(incompatible) / total_cells, 6) if total_cells else 0,
            "theoretical_configurations": theoretical,
            "feasible_configurations": feasible_count,
            "feasible_count_exact": not truncated,
            "solution_quotient": round(feasible_count / theoretical, 6) if theoretical and not truncated else None,
            "multi_part_rules": len(store.rules()),
        },
        "structure": {
            "connections": {key: sorted(value) for key, value in adjacency.items()},
            "isolated_dimensions": sorted(key for key, value in adjacency.items() if not value),
            "connected_as_single_model": _graph_connected(adjacency),
        },
        "activity": {
            "value_occurrences": dict(sorted(activity.items())),
            "inactive_values": inactive,
            "single_configuration_values": sorted(
                value_id for value_id, count in activity.items() if count == 1
            ) if not truncated else [],
            "complete": not truncated,
        },
        "warnings": [
            warning
            for warning in (
                "One or more dimensions have no pairwise constraint connection."
                if any(not value for value in adjacency.values()) else None,
                "The parameter graph is not connected as a single model."
                if not _graph_connected(adjacency) else None,
                f"Feasible enumeration reached the {max_configs:,} diagnostic cap; activity and solution quotient are incomplete."
                if truncated else None,
            )
            if warning
        ],
    }


def _graph_connected(adjacency: dict[str, set[str]]) -> bool:
    if not adjacency:
        return False
    seen: set[str] = set()
    pending = [next(iter(adjacency))]
    while pending:
        node = pending.pop()
        if node in seen:
            continue
        seen.add(node)
        pending.extend(adjacency[node] - seen)
    return len(seen) == len(adjacency)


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


def create_sample(
    store: Store,
    method: str,
    size: int,
    seed: int | None = None,
    strength: int = 2,
    candidate_pool: int | None = None,
    max_attempts: int | None = None,
) -> dict[str, Any]:
    if method not in {"random", "coverage"}:
        raise ZwickyError("Unknown sample method; expected random or coverage")
    if size <= 0:
        raise ZwickyError("Sample size must be positive")
    if method == "coverage" and strength != 2:
        raise ZwickyError("Only coverage strength 2 is currently supported")

    rng = random.Random(seed)
    pool_size = size if method == "random" else (candidate_pool or max(1_000, size * 50))
    if pool_size < size:
        raise ZwickyError("candidate-pool must be at least the requested sample size")
    candidates, implicit_diagnostics = implicit_feasible_candidates(
        store, pool_size, rng, max_attempts=max_attempts
    )
    if not candidates:
        raise ZwickyError("No feasible configurations available to sample")
    dimensions = store.dimensions()
    if method == "random":
        selected = candidates[:size]
    else:
        selected = select_coverage_sample(candidates, size, rng)

    selected = sorted(selected, key=lambda cfg: cfg["id"])
    config_ids = [cfg["id"] for cfg in selected]
    diagnostics = coverage_diagnostics(dimensions, candidates, selected)
    diagnostics["requested_size"] = size
    diagnostics["actual_size"] = len(selected)
    diagnostics["candidate_count"] = len(candidates)
    diagnostics.update(implicit_diagnostics)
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
            "kind": "implicit-uniform" if method == "random" else "implicit-uniform-pool",
            "candidate_count": len(candidates),
            "requested_pool_size": pool_size,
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
    summary = {
        "id": sample["id"],
        "method": sample["method"],
        "size": sample["size"],
        "candidate_source": sample["candidate_source"],
        "diagnostics": sample["diagnostics"],
    }
    for key in (
        "feature_model",
        "prior_precision",
        "model_id",
        "criterion",
        "acquisition",
        "exploration",
        "diversity",
        "tradeoffs",
    ):
        if key in sample:
            summary[key] = sample[key]
    return summary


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
    replicates: int = 1,
    rationale: str = "all",
    batch_size: int | None = None,
    criterion_ids: list[str] | None = None,
    prompt_settings: dict[str, Any] | None = None,
) -> str:
    payload = {
        "mode": mode,
        "scale": scale,
        "stakeholder_ids": stakeholder_ids,
        "config_ids": config_ids,
        "source": source,
        "replicates": replicates,
        "rationale": rationale,
        "batch_size": batch_size,
        "criterion_ids": criterion_ids or [],
        "prompt_settings": prompt_settings or {},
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
    store: Store,
    stakeholders: list[dict[str, Any]],
    replicates: int = 1,
    instruction: str | None = None,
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
            loaded_agents = list(loaded)
            if instruction is not None:
                for agent in loaded_agents:
                    agent.instruction = instruction
            agents.extend(_expand(loaded_agents, stakeholder["id"]))
            continue
        base = Agent(
            name=stakeholder["id"],
            traits={
                "stakeholder_id": stakeholder["id"],
                "stakeholder_name": stakeholder["name"],
                "stakeholder_description": stakeholder["description"],
                "stakeholder_kind": stakeholder.get("kind", "stakeholder"),
            },
            instruction=instruction or DEFAULT_UTILITY_AGENT_INSTRUCTION,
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
    rationale: str = "all",
    batch_size: int | None = None,
    criterion_refs: list[str] | None = None,
    instruction: str | None = None,
    rationale_question: str | None = None,
    low_label: str | None = None,
    high_label: str | None = None,
    presentation_ref: str | None = None,
) -> dict[str, Any]:
    if mode != "rate":
        raise ZwickyError("Only utility mode 'rate' is currently supported")
    if replicates < 1:
        raise ZwickyError("replicates must be at least 1")
    if rationale not in {"none", "all"}:
        raise ZwickyError("rationale must be 'none' or 'all'")
    if batch_size is not None and batch_size < 1:
        raise ZwickyError("batch-size must be at least 1")
    if scale < 2:
        raise ZwickyError("Utility scale must be at least 2")
    for option, value in {
        "instruction": instruction,
        "rationale-question": rationale_question,
        "low-label": low_label,
        "high-label": high_label,
    }.items():
        if value is not None and not value.strip():
            raise ZwickyError(f"--{option} cannot be empty")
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
    presentations: dict[str, dict[str, Any]] = {}
    if presentation_ref:
        from .presentations import load_presentations

        presentations = load_presentations(store, presentation_ref)
        missing = [cfg["id"] for cfg in configs if cfg["id"] not in presentations]
        if missing:
            raise ZwickyError(
                f"Presentation run {presentation_ref} does not cover {len(missing)} selected configurations"
            )
    criteria = selected_criteria(store, criterion_refs)
    all_agents = stakeholder_agent_list(
        store, stakeholders, replicates=replicates, instruction=instruction
    )
    scenarios = ScenarioList(
        [
            Scenario(
                {
                    "config_id": cfg["id"],
                    "source": source,
                    "values": [labels.get(value_id, value_id) for value_id in cfg["values"]],
                    "value_ids": cfg["values"],
                    "tensions": cfg.get("tensions", []),
                    "config_description": (
                        "\n\n".join(
                            part
                            for part in [
                                f"Configuration ID: {cfg['id']}",
                                presentations[cfg["id"]].get("title"),
                                presentations[cfg["id"]].get("description"),
                                presentations[cfg["id"]].get("writeup"),
                            ]
                            if part
                        )
                        if presentation_ref
                        else config_description(cfg, labels)
                    ),
                }
            )
            for cfg in configs
        ]
    )
    question_specs = criteria or [
        {
            "id": "utility",
            "name": "Overall utility",
            "question": (
                "Rate the utility of this complete product or feature configuration for your stakeholder "
                "perspective. Higher means more useful, attractive, adoptable, or strategically valuable."
            ),
            "direction": "maximize",
            "weight": 1.0,
        }
    ]
    questions = []
    questions_by_criterion: dict[str, list[Any]] = {}
    resolved_criterion_prompts = []
    for criterion in question_specs:
        criterion_id = criterion["id"]
        effective_low_label = low_label or (
            "very low" if criterion["direction"] == "maximize" else "very favorable"
        )
        effective_high_label = high_label or (
            "very high" if criterion["direction"] == "maximize" else "very unfavorable"
        )
        criterion_questions = [
            QuestionLinearScale(
                question_name=criterion_id,
                question_text=f'{criterion["question"]}\n\n{{{{ config_description }}}}',
                question_options=list(range(1, scale + 1)),
                option_labels={1: effective_low_label, scale: effective_high_label},
                include_comment=rationale == "all",
            )
        ]
        if rationale == "all":
            rationale_text = rationale_question or DEFAULT_UTILITY_RATIONALE_QUESTION
            rationale_text = rationale_text.replace("{criterion}", criterion["name"])
            criterion_questions.append(
                QuestionFreeText(
                    question_name=f"rationale_{criterion_id}",
                    question_text=(
                        f"{rationale_text}\n\n{{{{ config_description }}}}"
                    ),
                )
            )
        else:
            rationale_text = None
        questions.extend(criterion_questions)
        questions_by_criterion[criterion_id] = criterion_questions
        evaluator_ids = criterion.get("evaluators") or [item["id"] for item in stakeholders]
        resolved_prompt = {
            "criterion_id": criterion_id,
            "question": criterion["question"],
            "rationale_question": rationale_text,
            "low_label": effective_low_label,
            "high_label": effective_high_label,
        }
        if criterion.get("evaluators"):
            resolved_prompt["evaluators"] = evaluator_ids
        resolved_criterion_prompts.append(resolved_prompt)

    stakeholder_by_id = {item["id"]: item for item in stakeholders}
    grouped_criteria: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    for criterion in question_specs:
        evaluator_ids = tuple(criterion.get("evaluators") or stakeholder_by_id)
        unknown = [item for item in evaluator_ids if item not in stakeholder_by_id]
        if unknown:
            raise ZwickyError(
                f"Criterion {criterion['id']} references unknown evaluators: {', '.join(unknown)}"
            )
        grouped_criteria.setdefault(evaluator_ids, []).append(criterion)
    panels = []
    for evaluator_ids, panel_criteria in grouped_criteria.items():
        panel_stakeholders = [stakeholder_by_id[item] for item in evaluator_ids]
        panel_agents = stakeholder_agent_list(
            store, panel_stakeholders, replicates=replicates, instruction=instruction
        )
        panel_questions = [
            question
            for criterion in panel_criteria
            for question in questions_by_criterion[criterion["id"]]
        ]
        panels.append(
            {
                "evaluator_ids": list(evaluator_ids),
                "criteria": panel_criteria,
                "agents": panel_agents,
                "survey": Survey(panel_questions, name="zwicky_configuration_utility"),
                "questions": panel_questions,
            }
        )
    participating_ids = {
        evaluator_id for panel in panels for evaluator_id in panel["evaluator_ids"]
    }
    all_agents = stakeholder_agent_list(
        store,
        [item for item in stakeholders if item["id"] in participating_ids],
        replicates=replicates,
        instruction=instruction,
    )

    stakeholder_ids = [stakeholder["id"] for stakeholder in stakeholders]
    config_ids = [cfg["id"] for cfg in configs]
    prompt_settings = {
        "instruction": instruction or DEFAULT_UTILITY_AGENT_INSTRUCTION,
        "rationale_question": rationale_question or DEFAULT_UTILITY_RATIONALE_QUESTION,
        "low_label": low_label,
        "high_label": high_label,
        "scale_labels_use_direction_defaults": low_label is None and high_label is None,
        "resolved_criteria": resolved_criterion_prompts,
        "presentation": presentation_ref,
    }
    assessment_id = utility_assessment_id(
        mode,
        scale,
        stakeholder_ids,
        config_ids,
        source,
        replicates,
        rationale,
        batch_size,
        [criterion["id"] for criterion in question_specs],
        prompt_settings,
    )
    assessment_dir = utility_assessment_dir(store, assessment_id)
    assessment_dir.mkdir(parents=True, exist_ok=True)

    scenario_base = assessment_dir / "scenario_list.ep"
    effective_batch_size = batch_size or len(configs)
    scenario_batches = [scenarios[index : index + effective_batch_size] for index in range(0, len(scenarios), effective_batch_size)]
    multiple_panels = len(panels) > 1
    jobs_bases = []
    results_bases = []
    with redirect_stdout(StringIO()):
        # Retain the combined AgentList for backward-compatible inspection and previews.
        agent_save = all_agents.git.save(
            str(assessment_dir / "agent_list.ep"), message="Create utility stakeholder agent list"
        )
        scenario_save = scenarios.git.save(str(scenario_base), message="Create utility configuration scenarios")
        panel_manifests = []
        jobs_saves = []
        for panel_index, panel in enumerate(panels, 1):
            panel_tag = f"panel-{panel_index:02d}"
            agent_base = assessment_dir / (
                f"agent-list-{panel_tag}.ep" if multiple_panels else "agent_list.ep"
            )
            survey_base = assessment_dir / (
                f"survey-{panel_tag}.ep" if multiple_panels else "survey.ep"
            )
            panel_agent_save = panel["agents"].git.save(
                str(agent_base), message="Create utility evaluator panel"
            )
            panel_survey_save = panel["survey"].git.save(
                str(survey_base), message="Create utility panel survey"
            )
            panel_jobs = []
            for batch_index, scenario_batch in enumerate(scenario_batches, 1):
                if multiple_panels:
                    suffix = f"-{batch_index:04d}" if len(scenario_batches) > 1 else ""
                    jobs_base = assessment_dir / f"jobs-{panel_tag}{suffix}.ep"
                    results_base = assessment_dir / f"results-{panel_tag}{suffix}.ep"
                else:
                    jobs_base = assessment_dir / (
                        "jobs.ep" if len(scenario_batches) == 1 else f"jobs-{batch_index:04d}.ep"
                    )
                    results_base = assessment_dir / (
                        "results.ep" if len(scenario_batches) == 1 else f"results-{batch_index:04d}.ep"
                    )
                jobs = Jobs(
                    survey=panel["survey"],
                    agents=panel["agents"],
                    scenarios=ScenarioList(list(scenario_batch)),
                )
                saved = jobs.git.save(str(jobs_base), message="Create utility assessment jobs")
                jobs_saves.append(saved)
                jobs_bases.append(jobs_base)
                results_bases.append(results_base)
                panel_jobs.append(str(jobs_base))
            panel_manifests.append(
                {
                    "id": panel_tag,
                    "evaluators": panel["evaluator_ids"],
                    "criteria": [item["id"] for item in panel["criteria"]],
                    "agents": len(panel["agents"]),
                    "questions": len(panel["questions"]),
                    "agent_list": panel_agent_save["path"],
                    "survey": panel_survey_save["path"],
                    "jobs": panel_jobs,
                }
            )

    run_commands = [
        f"edsl run {jobs_base} --output {results_base}"
        for jobs_base, results_base in zip(jobs_bases, results_bases)
    ]

    manifest = {
        "id": assessment_id,
        "type": "utility",
        "mode": mode,
        "scale": scale,
        "replicates": replicates,
        "rationale": rationale,
        "batch_size": batch_size,
        "criteria": question_specs,
        "prompt_settings": prompt_settings,
        "source": source,
        "presentation": presentation_ref,
        "agent_list": agent_save["path"],
        "scenario_list": scenario_save["path"],
        "survey": panel_manifests[0]["survey"] if len(panel_manifests) == 1 else None,
        "panels": panel_manifests,
        "jobs": [saved["path"] for saved in jobs_saves],
        "results": [str(path) for path in results_bases],
        "stakeholders": len(stakeholders),
        "agents": len(all_agents),
        "configurations": len(configs),
        "questions": len(questions),
        "expected_jobs": sum(panel["agents"] * len(configs) for panel in panel_manifests),
        "expected_scores": sum(
            panel["agents"] * len(configs) * len(panel["criteria"])
            for panel in panel_manifests
        ),
        "shards": len(jobs_bases),
        "scenario_shards": len(scenario_batches),
        "configuration_ids": config_ids,
        "save_format": "edsl_git_ep",
        "run_command": run_commands[0] if len(run_commands) == 1 else None,
        "run_commands": run_commands,
        "run_contract": {
            "owner": "agent",
            "instruction": (
                "Zwicky has created the EDSL jobs package. The driving agent should run it "
                "directly with EDSL in its own environment, save results to the provided "
                "results path, then return to Zwicky for analysis and reporting."
            ),
            "jobs": [str(path) for path in jobs_bases],
            "results": [str(path) for path in results_bases],
        },
        "next_steps": [
            "Run each command in `run_commands`.",
            f"Run `zwicky utility ingest {assessment_id} --results <results.ep> [<more-results.ep> ...]`.",
            "Run `zwicky report template` for report structure, then write the final report in the calling agent's study writeup directory.",
        ],
    }
    write_json(assessment_dir / "manifest.json", manifest)
    return {**manifest, "manifest": str(assessment_dir / "manifest.json")}


def _result_sources(results_paths: str | Path | list[str | Path]) -> list[Path]:
    raw_paths = results_paths if isinstance(results_paths, list) else [results_paths]
    sources: list[Path] = []
    for raw_path in raw_paths:
        source = Path(raw_path).expanduser()
        if not source.is_absolute():
            source = Path.cwd() / source
        if source.is_dir() and source.suffix != ".ep":
            sources.extend(sorted(source.glob("*.ep")))
        else:
            sources.append(source)
    return sources


def ingest_utility_results(
    store: Store, assessment_ref: str, results_path: str | Path | list[str | Path]
) -> dict[str, Any]:
    manifest = find_utility_assessment(store, assessment_ref)
    assessment_dir = utility_assessment_dir(store, manifest["id"])
    sources = _result_sources(results_path)
    missing = [str(source) for source in sources if not source.exists()]
    if missing:
        raise ZwickyError(f"Utility results not found: {', '.join(missing)}")
    if not sources:
        raise ZwickyError("No utility result packages found")

    destinations = [Path(path) for path in manifest.get("ingested_results", [])]
    known_sources = {path.resolve() for path in destinations if path.exists()}
    for source in sources:
        if source.resolve() in known_sources:
            continue
        next_index = len(destinations) + 1
        destination = assessment_dir / (
            "results.ep"
            if manifest.get("shards", 1) == 1
            else f"results-{next_index:04d}.ep"
        )
        if source.resolve() != destination.resolve():
            copy_ep_artifact(source, destination)
        destinations.append(destination)
        known_sources.add(destination.resolve())
    manifest["ingested_results"] = [str(path) for path in destinations]
    write_json(assessment_dir / "manifest.json", manifest)
    analysis = analyze_utility_results(store, manifest["id"])
    return {
        "assessment": manifest["id"],
        "results": [str(path) for path in destinations],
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


def result_value(row: dict[str, Any], key: str) -> Any:
    """Read either a plain EDSL column or its namespaced representation."""
    if key in row:
        return row[key]
    for candidate, value in row.items():
        if candidate.rsplit(".", 1)[-1] == key:
            return value
    return None


def analyze_utility_rows(store: Store, manifest: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    labels = value_name_map(store.dimensions())
    configs = {cfg["id"]: cfg for cfg in selected_configurations(store, manifest.get("source") if manifest.get("source") != "all-configs" else None, manifest.get("source") == "all-configs")[1]}
    config_summaries = []
    stakeholder_summaries: dict[str, dict[str, Any]] = {}
    value_rollups: dict[str, list[float]] = {}
    scale = manifest.get("scale", 7)
    criteria = manifest.get("criteria") or [
        {"id": "utility", "name": "Overall utility", "direction": "maximize", "weight": 1.0}
    ]
    criteria_by_id = {criterion["id"]: criterion for criterion in criteria}

    observations: list[dict[str, Any]] = []
    long_rows = [row for row in rows if result_value(row, "config_id")]
    if long_rows:
        for row in long_rows:
            for criterion in criteria:
                criterion_id = criterion["id"]
                score = coerce_score(result_value(row, criterion_id))
                if score is None:
                    continue
                observations.append(
                    {
                        "config_id": result_value(row, "config_id"),
                        "criterion_id": criterion_id,
                        "stakeholder": result_value(row, "stakeholder_name") or result_value(row, "agent_name") or result_value(row, "agent_instruction") or "Stakeholder",
                        "agent_id": result_value(row, "agent_name") or result_value(row, "agent_id"),
                        "score": score,
                        "rationale": result_value(row, f"rationale_{criterion_id}") or result_value(row, f"{criterion_id}_comment") or (result_value(row, "rationale") if criterion_id == "utility" else "") or "",
                    }
                )
    else:
        # Compatibility with utility assessments created before configurations
        # became scenarios and each configuration had its own pair of questions.
        for config_id in manifest.get("configuration_ids", []):
            question = f"utility_{config_id.replace('-', '_')}"
            rationale_question = f"rationale_{config_id.replace('-', '_')}"
            for row in rows:
                score = coerce_score(row.get(question))
                if score is None:
                    continue
                observations.append(
                    {
                        "config_id": config_id,
                        "criterion_id": "utility",
                        "stakeholder": row.get("stakeholder_name") or row.get("agent_name") or row.get("agent_instruction") or "Stakeholder",
                        "agent_id": row.get("agent_name") or row.get("agent_id"),
                        "score": score,
                        "rationale": row.get(rationale_question, ""),
                    }
                )

    observations_by_config: dict[str, list[dict[str, Any]]] = {}
    for observation in observations:
        observations_by_config.setdefault(observation["config_id"], []).append(observation)

    for config_id in manifest.get("configuration_ids", []):
        scored_rows = []
        rationales = []
        criterion_scores: dict[str, list[float]] = {criterion["id"]: [] for criterion in criteria}
        stakeholder_criterion_scores: dict[str, dict[str, list[float]]] = {}
        for observation in observations_by_config.get(config_id, []):
            score = observation["score"]
            stakeholder = observation["stakeholder"]
            criterion_id = observation["criterion_id"]
            criterion_scores.setdefault(criterion_id, []).append(score)
            stakeholder_criterion_scores.setdefault(stakeholder, {}).setdefault(criterion_id, []).append(score)
            scored_rows.append({"stakeholder": stakeholder, "agent_id": observation["agent_id"], "criterion_id": criterion_id, "score": score, "rationale": observation["rationale"]})
            if observation["rationale"]:
                rationales.append({"stakeholder": stakeholder, "criterion_id": criterion_id, "text": observation["rationale"]})

        criterion_means = {
            criterion_id: round(sum(scores) / len(scores), 4)
            for criterion_id, scores in criterion_scores.items()
            if scores
        }
        weighted_parts = []
        for criterion_id, mean in criterion_means.items():
            criterion = criteria_by_id[criterion_id]
            oriented = mean if criterion["direction"] == "maximize" else scale + 1 - mean
            weighted_parts.append((oriented, float(criterion.get("weight", 1.0))))
        mean_score = (
            round(sum(score * weight for score, weight in weighted_parts) / sum(weight for _, weight in weighted_parts), 4)
            if weighted_parts
            else None
        )

        for stakeholder, stakeholder_scores in stakeholder_criterion_scores.items():
            parts = []
            for criterion_id, scores in stakeholder_scores.items():
                mean = sum(scores) / len(scores)
                criterion = criteria_by_id[criterion_id]
                oriented = mean if criterion["direction"] == "maximize" else scale + 1 - mean
                parts.append((oriented, float(criterion.get("weight", 1.0))))
            composite = sum(score * weight for score, weight in parts) / sum(weight for _, weight in parts)
            stakeholder_summary = stakeholder_summaries.setdefault(
                stakeholder,
                {"stakeholder": stakeholder, "scores": [], "top_configurations": []},
            )
            stakeholder_summary["scores"].append({"config_id": config_id, "score": round(composite, 4)})
        cfg = configs.get(config_id, {"id": config_id, "values": []})
        for value_id in cfg.get("values", []):
            if mean_score is not None:
                value_rollups.setdefault(value_id, []).append(mean_score)
        config_summaries.append(
            {
                "config_id": config_id,
                "values": [labels.get(value_id, value_id) for value_id in cfg.get("values", [])],
                "value_ids": cfg.get("values", []),
                "mean_score": mean_score,
                "criterion_means": criterion_means,
                "ratings": len(observations_by_config.get(config_id, [])),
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
    expected_jobs = manifest.get("expected_jobs", manifest.get("agents", 0) * len(manifest.get("configuration_ids", [])))
    expected_scores = manifest.get("expected_scores", expected_jobs * len(criteria))
    return {
        "assessment": manifest["id"],
        "mode": manifest.get("mode", "rate"),
        "scale": scale,
        "rows": len(rows),
        "scores": observations,
        "expected_jobs": expected_jobs,
        "expected_scores": expected_scores,
        "completed_jobs": len({(item["config_id"], item["agent_id"], item["stakeholder"]) for item in observations}),
        "completed_scores": len(observations),
        "completion_rate": round(len(observations) / expected_scores, 4) if expected_scores else None,
        "criteria": criteria,
        "top_configurations": config_summaries[:100],
        "configuration_count": len(config_summaries),
        "ranking": config_summaries,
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
        result_paths = [Path(path) for path in manifest.get("ingested_results", [])]
        if not result_paths:
            configured = manifest.get("results", [str(assessment_dir / "results.ep")])
            result_paths = [Path(path) for path in (configured if isinstance(configured, list) else [configured])]
            result_paths = [path for path in result_paths if path.exists()]
        if not result_paths:
            raise ZwickyError(
                f"No utility results found for assessment {manifest['id']}; run the EDSL jobs package, "
                f"then use `zwicky utility ingest {manifest['id']} --results <results.ep>`"
            )
        rows = []
        for results_path in result_paths:
            rows.extend(Results.git.load(results_path).to_dicts())
    else:
        rows = results.to_dicts()
    analysis = analyze_utility_rows(store, manifest, rows)
    analysis_path = assessment_dir / "analysis.json"
    ranking = analysis.pop("ranking")
    scores = analysis.pop("scores")
    ranking_path = assessment_dir / "ranking.jsonl"
    scores_path = assessment_dir / "scores.jsonl"
    write_jsonl(ranking_path, ranking)
    write_jsonl(scores_path, scores)
    analysis["ranking"] = str(ranking_path)
    analysis["scores"] = str(scores_path)
    write_json(analysis_path, analysis)
    manifest["analysis"] = str(analysis_path)
    write_json(assessment_dir / "manifest.json", manifest)
    return {"assessment": manifest["id"], "path": str(analysis_path), "rows": len(rows)}


def utility_ranking(store: Store, assessment_ref: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    manifest = find_utility_assessment(store, assessment_ref)
    analysis_path = utility_assessment_dir(store, manifest["id"]) / "analysis.json"
    if not analysis_path.exists():
        raise ZwickyError(f"Analyze utility assessment {manifest['id']} before requesting a frontier")
    analysis = read_json(analysis_path, {})
    ranking_path = Path(analysis.get("ranking", ""))
    if not ranking_path.exists():
        raise ZwickyError(f"Utility ranking not found for assessment {manifest['id']}")
    return manifest, read_jsonl(ranking_path)


def pareto_frontier(
    store: Store,
    assessment_ref: str,
    criterion_refs: list[str],
) -> dict[str, Any]:
    if len(criterion_refs) < 2:
        raise ZwickyError("Pareto analysis requires at least two criteria")
    manifest, ranking = utility_ranking(store, assessment_ref)
    available = {item["id"]: item for item in manifest.get("criteria", [])}
    criterion_ids = []
    criteria = []
    for ref in criterion_refs:
        ref_id = slugify(ref).replace("-", "_")
        matches = [item for item in available.values() if item["id"] == ref_id or item["name"] == ref]
        if len(matches) != 1:
            raise ZwickyError(f"Criterion not found in assessment: {ref}")
        criterion_ids.append(matches[0]["id"])
        criteria.append(matches[0])

    candidates = [row for row in ranking if all(cid in row.get("criterion_means", {}) for cid in criterion_ids)]

    def dominates(left: dict[str, Any], right: dict[str, Any]) -> bool:
        weakly_better = True
        strictly_better = False
        for criterion in criteria:
            left_score = left["criterion_means"][criterion["id"]]
            right_score = right["criterion_means"][criterion["id"]]
            if criterion["direction"] == "maximize":
                weakly_better &= left_score >= right_score
                strictly_better |= left_score > right_score
            else:
                weakly_better &= left_score <= right_score
                strictly_better |= left_score < right_score
        return weakly_better and strictly_better

    # Maintain only the current skyline. This is typically O(n × frontier-size)
    # rather than comparing every pair, which matters for exhaustive 10K+ runs.
    frontier_rows: list[dict[str, Any]] = []
    for candidate in candidates:
        if any(dominates(existing, candidate) for existing in frontier_rows):
            continue
        frontier_rows = [existing for existing in frontier_rows if not dominates(candidate, existing)]
        frontier_rows.append(candidate)
    frontier_ids = {candidate["config_id"] for candidate in frontier_rows}
    points = [
        {
            "config_id": row["config_id"],
            "values": row.get("values", []),
            "value_ids": row.get("value_ids", []),
            "mean_score": row.get("mean_score"),
            "scores": {criterion_id: row["criterion_means"][criterion_id] for criterion_id in criterion_ids},
            "frontier": row["config_id"] in frontier_ids,
        }
        for row in candidates
    ]
    return {
        "assessment": manifest["id"],
        "criteria": criteria,
        "configurations": len(points),
        "frontier_count": len(frontier_ids),
        "points": points,
    }


def select_frontier_portfolio(
    store: Store,
    assessment_ref: str,
    criterion_refs: list[str],
    size: int,
) -> dict[str, Any]:
    if size < 1:
        raise ZwickyError("Portfolio size must be positive")
    frontier = pareto_frontier(store, assessment_ref, criterion_refs)
    candidates = [point for point in frontier["points"] if point["frontier"]]
    if not candidates:
        raise ZwickyError("No completely scored configurations are available for a portfolio")

    def distance(left: dict[str, Any], right: dict[str, Any]) -> int:
        left_values = set(left.get("value_ids", []))
        right_values = set(right.get("value_ids", []))
        return len(left_values ^ right_values) // 2

    selected = [max(candidates, key=lambda point: (point.get("mean_score") or 0, point["config_id"]))]
    remaining = [point for point in candidates if point["config_id"] != selected[0]["config_id"]]
    while remaining and len(selected) < size:
        chosen = max(
            remaining,
            key=lambda point: (
                min(distance(point, existing) for existing in selected),
                point.get("mean_score") or 0,
                point["config_id"],
            ),
        )
        selected.append(chosen)
        remaining.remove(chosen)
    return {
        "assessment": assessment_ref,
        "criteria": frontier["criteria"],
        "requested_size": size,
        "size": len(selected),
        "frontier_count": frontier["frontier_count"],
        "configurations": selected,
    }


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


def decision_handoff_summary(store: Store) -> dict[str, Any]:
    assessments = []
    for manifest in store.utility_assessments():
        assessment_dir = utility_assessment_dir(store, manifest["id"])
        decision_dir = assessment_dir / "decision"
        artifacts = sorted(str(path) for path in decision_dir.glob("*.json")) if decision_dir.exists() else []
        artifact_names = [Path(path).name for path in artifacts]
        analysis_path = assessment_dir / "analysis.json"
        ranking = read_jsonl(assessment_dir / "ranking.jsonl") if analysis_path.exists() else []
        criteria = [row["id"] for row in manifest.get("criteria", [])]
        criteria_arg = ",".join(criteria)
        top_ids = [row["config_id"] for row in ranking[:3]]
        missing_commands = []
        if "preview.json" not in artifact_names:
            missing_commands.append(f"zwicky utility preview {manifest['id']} --human")
        if not analysis_path.exists():
            if manifest.get("ingested_results"):
                missing_commands.append(f"zwicky utility analyze {manifest['id']}")
            else:
                missing_commands.extend(manifest.get("run_commands", []))
                missing_commands.append(
                    f"zwicky utility ingest {manifest['id']} --results <results.ep> [<more-results.ep> ...]"
                )
        else:
            if "disagreement.json" not in artifact_names:
                missing_commands.append(f"zwicky utility disagreement {manifest['id']} --human")
            if len(criteria) >= 2 and not any(name.startswith("sensitivity-") for name in artifact_names):
                missing_commands.append(
                    f"zwicky utility sensitivity {manifest['id']} --criteria {criteria_arg} --human"
                )
            if len(top_ids) >= 2 and not any(name.startswith("comparison-") for name in artifact_names):
                missing_commands.append(
                    f"zwicky utility compare {manifest['id']} --configs {' '.join(top_ids)} --human"
                )
            if len(criteria) >= 2 and not any(name.startswith("shortlist-") for name in artifact_names):
                missing_commands.append(
                    f"zwicky utility shortlist {manifest['id']} --criteria {criteria_arg} --size 6 --human"
                )
        assessments.append(
            {
                "assessment": manifest["id"],
                "analysis": str(analysis_path) if analysis_path.exists() else None,
                "decision_artifacts": artifacts,
                "next_artifact_commands": missing_commands,
                "ready_for_report_agent": analysis_path.exists() and not missing_commands,
            }
        )
    return {
        "purpose": "Structured evidence handoff for the separate agent that writes the final report.",
        "assessments": assessments,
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
            "decision_handoff": decision_handoff_summary(store),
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
            "zwicky -C <project-dir> utility preview <utility-id>",
            "zwicky -C <project-dir> utility compare <utility-id> --configs <id-a> <id-b>",
            "zwicky -C <project-dir> utility disagreement <utility-id>",
            "zwicky -C <project-dir> utility sensitivity <utility-id> --criteria a,b,c",
            "zwicky -C <project-dir> utility shortlist <utility-id> --criteria a,b,c --size 6",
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
    handoff = decision_handoff_summary(store)
    decision_paths = [
        path
        for assessment in handoff["assessments"]
        for path in assessment["decision_artifacts"]
    ]
    decision_lines = "\n".join(f"- `{path}`" for path in decision_paths) or "- [No decision handoff artifacts yet. Follow `zwicky guide`.]"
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

Decision handoff artifacts:

{decision_lines}

[Use the comparison, disagreement, sensitivity, and shortlist artifacts to summarize leading configurations, stakeholder differences, weight stability, value-level patterns, and rationales.]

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
    elif utility_assessments:
        handoff = decision_handoff_summary(store)
        latest_handoff = handoff["assessments"][-1]
        if latest_handoff["next_artifact_commands"]:
            phase = "review_utility"
            command = latest_handoff["next_artifact_commands"][0]
        elif not any(cfg.get("promising") for cfg in configs):
            phase = "select_promising"
            command = "zwicky config promote <cfg_id>"
        else:
            phase = "complete"
            command = "zwicky report guide"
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
        "decision_handoff": decision_handoff_summary(store),
    }
