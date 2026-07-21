from __future__ import annotations

from pathlib import Path
import json

import numpy as np
from edsl import Agent, AgentList, Jobs, ScenarioList, Survey

from zwicky.core import Store, add_stakeholder, create_sample
from zwicky.preference import _softmax_fit, build_preference_assessment, create_preference_design

from test_sampling import build_small_project


def test_balanced_preference_design_uses_bounded_pairs_and_prices(tmp_path: Path) -> None:
    _, store = build_small_project(tmp_path)
    add_stakeholder(store, "Lunch buyers", "People choosing lunch")
    sample = create_sample(store, "coverage", size=6, seed=11)

    design = create_preference_design(
        store,
        pairs=8,
        prices=[6, 8, 10],
        sample_ref=sample["id"],
        evaluator_refs=["lunch-buyers"],
        seed=17,
    )

    assert design["pair_count"] == 8
    assert design["configuration_count"] == 6
    assert design["evaluators"] == ["lunch-buyers"]
    assert design["outside_option"] is True
    assert set(design["diagnostics"]["price_levels"]) == {6, 8, 10}
    assert all(pair["left_config_id"] != pair["right_config_id"] for pair in design["pairs"])


def test_preference_build_preserves_imported_agent_list(tmp_path: Path) -> None:
    project, store = build_small_project(tmp_path)
    source = tmp_path / "buyers.ep"
    AgentList(
        [
            Agent(name="buyer_one", traits={"segment": "weekday"}),
            Agent(name="buyer_two", traits={"segment": "weekend"}),
        ]
    ).git.save(source, message="Test buyer panel")
    add_stakeholder(
        store,
        "Buyer panel",
        "Imported customer evaluators",
        agent_list_path=source,
    )
    sample = create_sample(store, "random", size=4, seed=7)
    design = create_preference_design(
        store,
        pairs=3,
        prices=[7, 9],
        sample_ref=sample["id"],
        evaluator_refs=["buyer-panel"],
        seed=5,
    )
    assessment = build_preference_assessment(
        store,
        design["id"],
        question="Which lunch would you choose at the stated price?",
    )

    destination = project / ".zwicky" / "preference" / "assessments" / assessment["id"]
    agents = AgentList.git.load(destination / "agent_list.ep")
    survey = Survey.git.load(destination / "survey.ep")
    jobs = Jobs.git.load(destination / "jobs.ep")
    assert [agent.name for agent in agents] == ["buyer_one", "buyer_two"]
    assert len(jobs.agents) == 2
    assert assessment["expected_choices"] == 6
    assert survey.questions[0].question_options == [
        "Option A",
        "Option B",
        "They seem about the same",
        "Neither",
    ]
    assert survey.questions[0].question_text.startswith(
        "Which lunch would you choose at the stated price?"
    )
    scenarios = ScenarioList.git.load(destination / "scenario_list.ep")
    assert "| **Option A** |" in scenarios[0]["comparison_description"]
    human_survey = Survey.git.load(destination / "human_survey.ep")
    assert len(human_survey.questions) == 3
    assert "| **Option A** |" in human_survey.questions[0].question_text
    schema = json.loads((destination / "humanize.json").read_text())
    assert set(schema["questions"]) == {
        "preference_choice_0", "preference_choice_1", "preference_choice_2"
    }
    assert all(
        item["format"] == {"type": "radio"}
        for item in schema["questions"].values()
    )
    assert ".edsl-question-text" in schema["survey"]["custom_css"]
    assert "edsl humanize create" in assessment["humanize_create_command"]
    assert "human_survey.ep" in assessment["humanize_create_command"]
    assert "--scenario_method" not in assessment["humanize_create_command"]
    assert assessment["human_input_handoff"]["wait"].startswith("End the turn")


def test_choice_model_respects_binary_and_outside_likelihoods() -> None:
    cheaper = np.array([1.0, 6.0])
    dearer = np.array([1.0, 10.0])
    binary_rows = [(cheaper, dearer, 0)] * 8 + [(dearer, cheaper, 1)] * 8
    binary_theta, binary_covariance, binary_diagnostics = _softmax_fit(
        binary_rows, prior_precision=1.0, outside_option=False
    )
    outside_theta, outside_covariance, outside_diagnostics = _softmax_fit(
        binary_rows + [(dearer, cheaper, 2)] * 2 + [(cheaper, dearer, 3)] * 2,
        prior_precision=1.0,
        outside_option=True,
    )

    assert binary_theta[-1] < 0
    assert outside_theta[-1] < 0
    assert binary_covariance.shape == outside_covariance.shape == (2, 2)
    assert binary_diagnostics["accuracy"] > 0.9
    assert outside_diagnostics["accuracy"] > 0.7
