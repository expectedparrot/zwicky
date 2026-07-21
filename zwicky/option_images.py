from __future__ import annotations

import hashlib
import json
import base64
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from typing import Any, Iterable

from .core import (
    Store,
    ZwickyError,
    copy_ep_artifact,
    read_json,
    read_jsonl,
    write_json,
    write_jsonl,
)


def option_images_root(store: Store) -> Path:
    return store.root / "images"


def _runs_root(store: Store) -> Path:
    return option_images_root(store) / "runs"


def _assets_root(store: Store) -> Path:
    return option_images_root(store) / "assets"


def _index_path(store: Store) -> Path:
    return option_images_root(store) / "images.jsonl"


def _project_relative(store: Store, path: Path) -> str:
    return str(path.resolve().relative_to(store.root.resolve()))


def _project_path(store: Store, value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else store.root / path


def option_image_sets(store: Store) -> list[dict[str, Any]]:
    root = _runs_root(store)
    if not root.exists():
        return []
    return [read_json(path, {}) for path in sorted(root.glob("*/manifest.json"))]


def option_image_records(store: Store, image_set_ref: str | None = None) -> list[dict[str, Any]]:
    rows = read_jsonl(_index_path(store))
    if image_set_ref is None:
        return rows
    manifest = find_option_image_set(store, image_set_ref)
    return [row for row in rows if row.get("run_id") == manifest["id"]]


def find_option_image_set(store: Store, image_set_ref: str) -> dict[str, Any]:
    matches = [
        item
        for item in option_image_sets(store)
        if item.get("id") == image_set_ref or item.get("name") == image_set_ref
    ]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise ZwickyError(f"Ambiguous option image run: {image_set_ref}")
    raise ZwickyError(f"Unknown option image run: {image_set_ref}")


def load_option_images(store: Store, image_set_ref: str) -> dict[str, Any]:
    try:
        from edsl import FileStore
    except ImportError as exc:
        raise ZwickyError("EDSL is required to load option images") from exc
    records = option_image_records(store, image_set_ref)
    return {
        str(row["config_id"]): FileStore(str(_project_path(store, row["asset_path"])))
        for row in records
    }


def _suffix(image: Any) -> str:
    suffix = str(getattr(image, "suffix", "") or "").lower().lstrip(".")
    if suffix:
        return suffix
    mime = str(getattr(image, "mime_type", ""))
    return {"image/jpeg": "jpeg", "image/png": "png", "image/webp": "webp"}.get(
        mime, "img"
    )


def _content_hash(image: Any) -> str:
    try:
        payload = base64.b64decode(image.base64_string)
    except Exception as exc:
        raise ZwickyError("Could not decode an image FileStore for local storage") from exc
    return hashlib.sha256(payload).hexdigest()


def save_option_images(
    store: Store,
    records: Iterable[dict[str, Any]],
    *,
    name: str | None = None,
    source: str | None = None,
    config_field: str = "scenario.config_id",
    image_field: str = "answer.configuration_image",
    description_field: str | None = "scenario.description",
) -> dict[str, Any]:
    known_configs = {str(item["id"]) for item in store.configs()}
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for record in records:
        config_id = str(record.get("config_id", "")).strip()
        image = record.get("image")
        if not config_id:
            raise ZwickyError("Every option image requires a configuration ID")
        if config_id in seen:
            raise ZwickyError(f"Duplicate option image for configuration: {config_id}")
        if known_configs and config_id not in known_configs:
            raise ZwickyError(f"Option image references an unknown configuration: {config_id}")
        if image is None or not str(getattr(image, "mime_type", "")).startswith("image/"):
            raise ZwickyError(f"Stored value for {config_id} is not an image FileStore")
        seen.add(config_id)
        rows.append(
            {
                "config_id": config_id,
                "description": record.get("description"),
                "image": image,
                "asset_hash": _content_hash(image),
            }
        )
    if not rows:
        raise ZwickyError("No option images were found")

    identity = [
        {"config_id": row["config_id"], "asset_hash": row["asset_hash"]}
        for row in sorted(rows, key=lambda item: item["config_id"])
    ]
    digest = hashlib.sha1(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()[:8]
    run_id = f"image-run-{digest}"
    destination = _runs_root(store) / run_id
    manifest_path = destination / "manifest.json"
    if manifest_path.exists():
        return read_json(manifest_path, {})

    destination.mkdir(parents=True, exist_ok=True)
    _assets_root(store).mkdir(parents=True, exist_ok=True)
    existing = read_jsonl(_index_path(store))
    indexed: list[dict[str, Any]] = []
    for row in rows:
        asset_path = _assets_root(store) / f"{row['asset_hash']}.{_suffix(row['image'])}"
        if not asset_path.exists():
            row["image"].write(str(asset_path))
        image_id = "option-image-" + hashlib.sha1(
            f"{run_id}|{row['config_id']}|{row['asset_hash']}".encode()
        ).hexdigest()[:10]
        indexed.append(
            {
                "id": image_id,
                "config_id": row["config_id"],
                "asset_hash": row["asset_hash"],
                "asset_path": _project_relative(store, asset_path),
                "mime_type": str(row["image"].mime_type),
                "description": row["description"],
                "role": "primary",
                "variant": 1,
                "run_id": run_id,
            }
        )
    write_jsonl(_index_path(store), [*existing, *indexed])

    results_artifact = None
    if source:
        source_path = Path(source).expanduser()
        if source_path.exists():
            results_path = destination / "results.ep"
            copy_ep_artifact(source_path.resolve(), results_path)
            results_artifact = _project_relative(store, results_path)

    coverage = len(rows) / len(known_configs) if known_configs else None
    manifest = {
        "id": run_id,
        "type": "option-image-run",
        "name": name or run_id,
        "count": len(rows),
        "configuration_count": len(known_configs),
        "coverage": coverage,
        "config_ids": sorted(seen),
        "image_ids": [row["id"] for row in indexed],
        "results": results_artifact,
        "source": source,
        "fields": {
            "config": config_field,
            "image": image_field,
            "description": description_field,
        },
    }
    write_json(manifest_path, manifest)
    return manifest


def export_option_images(
    store: Store,
    image_set_ref: str,
    output: str | Path | None = None,
) -> dict[str, Any]:
    try:
        from edsl import FileStore, Scenario, ScenarioList
    except ImportError as exc:
        raise ZwickyError("EDSL is required to export option images") from exc
    manifest = find_option_image_set(store, image_set_ref)
    records = option_image_records(store, manifest["id"])
    scenarios = ScenarioList(
        [
            Scenario(
                {
                    "config_id": row["config_id"],
                    "description": row.get("description"),
                    "image": FileStore(str(_project_path(store, row["asset_path"]))),
                    "image_id": row["id"],
                    "asset_hash": row["asset_hash"],
                }
            )
            for row in records
        ]
    )
    destination = (
        Path(output).expanduser().resolve()
        if output
        else option_images_root(store) / "exports" / manifest["id"] / "scenario_list.ep"
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    with redirect_stdout(StringIO()):
        saved = scenarios.git.save(destination, message="Export stored option images")
    return {
        "image_run": manifest["id"],
        "count": len(records),
        "scenario_list": saved["path"],
    }


def ingest_option_images(
    store: Store,
    results_path: str | Path,
    *,
    name: str | None = None,
    config_field: str = "scenario.config_id",
    image_field: str = "answer.configuration_image",
    description_field: str | None = "scenario.description",
) -> dict[str, Any]:
    try:
        from edsl import Results
    except ImportError as exc:
        raise ZwickyError("EDSL is required to ingest option images") from exc
    source = Path(results_path).expanduser().resolve()
    if not source.exists():
        raise ZwickyError(f"Image results not found: {source}")
    try:
        results = Results.git.load(source)
        config_ids = results.select(config_field).to_list()
        images = results.select(image_field).to_list()
        descriptions = (
            results.select(description_field).to_list()
            if description_field
            else [None] * len(config_ids)
        )
    except Exception as exc:
        raise ZwickyError(f"Could not read option images from EDSL Results: {exc}") from exc
    if not (len(config_ids) == len(images) == len(descriptions)):
        raise ZwickyError("Selected config, image, and description fields have different lengths")
    return save_option_images(
        store,
        [
            {"config_id": config_id, "image": image, "description": description}
            for config_id, image, description in zip(config_ids, images, descriptions)
        ],
        name=name,
        source=str(source),
        config_field=config_field,
        image_field=image_field,
        description_field=description_field,
    )
