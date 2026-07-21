from __future__ import annotations

from pathlib import Path

from edsl import ScenarioList

from test_sampling import build_small_project
from zwicky.core import (
    add_stakeholder,
    build_utility_assessment,
    create_sample,
    generate_configs,
    selected_configurations,
)
from zwicky.presentations import load_presentations, save_presentations


def test_stored_presentations_can_be_used_as_utility_evaluation_text(tmp_path: Path) -> None:
    project, store = build_small_project(tmp_path)
    generate_configs(store)
    add_stakeholder(store, "Buyer", "A prospective customer")
    sample = create_sample(store, "random", size=3, seed=5)
    _, configs = selected_configurations(store, sample["id"])
    presentation = save_presentations(
        store,
        [
            {
                "config_id": config["id"],
                "title": f"Concept {index}",
                "description": "Compact evaluation description",
                "writeup": f"This is the stored concept writeup number {index}.",
            }
            for index, config in enumerate(configs, 1)
        ],
        name="Evaluation writeups",
    )

    stored = load_presentations(store, presentation["id"])
    assert set(stored) == {config["id"] for config in configs}
    assessment = build_utility_assessment(
        store,
        sample_ref=sample["id"],
        presentation_ref=presentation["id"],
    )
    scenarios = ScenarioList.git.load(assessment["scenario_list"])
    assert "stored concept writeup" in scenarios[0]["config_description"]
    assert assessment["presentation"] == presentation["id"]
