from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Iterable

from .core import Store, ZwickyError, copy_ep_artifact, read_json, read_jsonl, write_json, write_jsonl


def presentations_root(store: Store) -> Path:
    return store.root / "presentations"


def presentation_runs(store: Store) -> list[dict[str, Any]]:
    root = presentations_root(store) / "runs"
    if not root.exists():
        return []
    return [read_json(path, {}) for path in sorted(root.glob("*/manifest.json"))]


def find_presentation_run(store: Store, ref: str) -> dict[str, Any]:
    matches = [row for row in presentation_runs(store) if ref in {row.get("id"), row.get("name")}]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise ZwickyError(f"Ambiguous presentation run: {ref}")
    raise ZwickyError(f"Unknown presentation run: {ref}")


def presentation_records(store: Store, ref: str | None = None) -> list[dict[str, Any]]:
    rows = read_jsonl(presentations_root(store) / "presentations.jsonl")
    if ref is None:
        return rows
    run = find_presentation_run(store, ref)
    return [row for row in rows if row.get("run_id") == run["id"]]


def load_presentations(store: Store, ref: str) -> dict[str, dict[str, Any]]:
    return {row["config_id"]: row for row in presentation_records(store, ref)}


def save_presentations(
    store: Store,
    records: Iterable[dict[str, Any]],
    *,
    name: str | None = None,
    source: str | None = None,
    fields: dict[str, str | None] | None = None,
) -> dict[str, Any]:
    known = {row["id"] for row in store.configs()}
    normalized = []
    seen = set()
    for record in records:
        config_id = str(record.get("config_id", "")).strip()
        writeup = str(record.get("writeup", "")).strip()
        if not config_id or not writeup:
            raise ZwickyError("Every presentation requires a configuration ID and writeup")
        if config_id in seen:
            raise ZwickyError(f"Duplicate presentation for configuration: {config_id}")
        if known and config_id not in known:
            raise ZwickyError(f"Presentation references an unknown configuration: {config_id}")
        seen.add(config_id)
        normalized.append(
            {
                "config_id": config_id,
                "title": str(record.get("title") or "").strip() or None,
                "description": str(record.get("description") or "").strip() or None,
                "writeup": writeup,
            }
        )
    if not normalized:
        raise ZwickyError("No configuration presentations were found")
    identity = sorted(normalized, key=lambda row: row["config_id"])
    digest = hashlib.sha1(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:8]
    run_id = f"presentation-run-{digest}"
    destination = presentations_root(store) / "runs" / run_id
    manifest_path = destination / "manifest.json"
    if manifest_path.exists():
        return read_json(manifest_path, {})
    destination.mkdir(parents=True, exist_ok=True)
    existing = read_jsonl(presentations_root(store) / "presentations.jsonl")
    indexed = []
    for row in normalized:
        presentation_id = "presentation-" + hashlib.sha1(
            f"{run_id}|{row['config_id']}".encode()
        ).hexdigest()[:10]
        indexed.append({"id": presentation_id, "run_id": run_id, **row})
    write_jsonl(presentations_root(store) / "presentations.jsonl", [*existing, *indexed])
    results_artifact = None
    if source and Path(source).expanduser().exists():
        result_path = destination / "results.ep"
        copy_ep_artifact(Path(source).expanduser().resolve(), result_path)
        results_artifact = str(result_path.relative_to(store.root))
    manifest = {
        "id": run_id,
        "type": "presentation-run",
        "name": name or run_id,
        "count": len(indexed),
        "configuration_count": len(known),
        "coverage": len(indexed) / len(known) if known else None,
        "configuration_ids": sorted(seen),
        "presentation_ids": [row["id"] for row in indexed],
        "results": results_artifact,
        "source": source,
        "fields": fields or {},
    }
    write_json(manifest_path, manifest)
    return manifest


def ingest_presentations(
    store: Store,
    results_path: str | Path,
    *,
    name: str | None = None,
    config_field: str = "scenario.config_id",
    writeup_field: str = "answer.concept_writeup",
    title_field: str | None = None,
    description_field: str | None = "scenario.description",
) -> dict[str, Any]:
    try:
        from edsl import Results
    except ImportError as exc:
        raise ZwickyError("EDSL is required to ingest presentations") from exc
    source = Path(results_path).expanduser().resolve()
    if not source.exists():
        raise ZwickyError(f"Presentation results not found: {source}")
    try:
        results = Results.git.load(source)
        config_ids = results.select(config_field).to_list()
        writeups = results.select(writeup_field).to_list()
        titles = results.select(title_field).to_list() if title_field else [None] * len(config_ids)
        descriptions = (
            results.select(description_field).to_list()
            if description_field
            else [None] * len(config_ids)
        )
    except Exception as exc:
        raise ZwickyError(f"Could not read presentations from EDSL Results: {exc}") from exc
    if len({len(config_ids), len(writeups), len(titles), len(descriptions)}) != 1:
        raise ZwickyError("Selected presentation fields have different lengths")
    return save_presentations(
        store,
        [
            {"config_id": c, "writeup": w, "title": t, "description": d}
            for c, w, t, d in zip(config_ids, writeups, titles, descriptions)
        ],
        name=name,
        source=str(source),
        fields={
            "config": config_field,
            "writeup": writeup_field,
            "title": title_field,
            "description": description_field,
        },
    )
