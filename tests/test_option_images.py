from __future__ import annotations

from pathlib import Path

from PIL import Image
from edsl import FileStore, ScenarioList

from test_sampling import build_small_project
from zwicky.core import generate_configs
from zwicky.option_images import (
    export_option_images,
    find_option_image_set,
    load_option_images,
    option_image_records,
    option_image_sets,
    save_option_images,
)


def _image(path: Path, color: str) -> FileStore:
    Image.new("RGB", (8, 6), color=color).save(path)
    return FileStore(str(path))


def test_option_image_set_persists_native_filestores_by_configuration(tmp_path: Path) -> None:
    project, store = build_small_project(tmp_path)
    generate_configs(store)
    configs = store.configs()[:2]
    stored = save_option_images(
        store,
        [
            {
                "config_id": configs[0]["id"],
                "description": "First option",
                "image": _image(tmp_path / "first.png", "red"),
            },
            {
                "config_id": configs[1]["id"],
                "description": "Second option",
                "image": _image(tmp_path / "second.png", "blue"),
            },
        ],
        name="Prototype renders",
        source="generated-results.ep",
    )

    assert stored["id"].startswith("image-run-")
    assert stored["name"] == "Prototype renders"
    assert stored["count"] == 2
    assert stored["coverage"] == 2 / len(store.configs())
    assert find_option_image_set(store, "Prototype renders")["id"] == stored["id"]
    assert option_image_sets(store) == [stored]

    records = option_image_records(store, stored["id"])
    assert [row["description"] for row in records] == ["First option", "Second option"]
    assert all(row["asset_path"].startswith("images/assets/") for row in records)
    assert all((project / ".zwicky" / row["asset_path"]).exists() for row in records)
    loaded = load_option_images(store, stored["id"])
    assert set(loaded) == {configs[0]["id"], configs[1]["id"]}

    exported = export_option_images(store, stored["id"])
    scenarios = ScenarioList.git.load(exported["scenario_list"])
    assert [row["description"] for row in scenarios] == ["First option", "Second option"]
    assert all(row["image"].mime_type == "image/png" for row in scenarios)
