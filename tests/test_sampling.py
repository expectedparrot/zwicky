from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from pathlib import Path

from zwicky.core import (
    Store,
    add_rule,
    add_dimension,
    analyze_utility_results,
    build_utility_assessment,
    create_sample,
    generate_configs,
    guide,
    infer_configurations,
    iter_feasible_configs,
    model_diagnostics,
    report_template,
    set_cca,
    ZwickyError,
)
from zwicky.decision import (
    create_shortlist,
    utility_preview,
    weight_sensitivity,
)


REPO_ROOT = Path(__file__).resolve().parents[1]


def run_cli(cwd: Path, *args: str) -> dict | list:
    result = subprocess.run(
        [sys.executable, "-m", "zwicky", *args],
        cwd=cwd,
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
        check=True,
        text=True,
        capture_output=True,
    )
    return json.loads(result.stdout)


def build_small_project(tmp_path: Path) -> tuple[Path, Store]:
    run_cli(tmp_path, "init", "Sampler", "--problem", "Choose concepts to assess")
    project = tmp_path / "sampler"
    run_cli(project, "dim", "add", "mechanism", "--values", "uv,filter,reminder")
    run_cli(project, "dim", "add", "audience", "--values", "parents,athletes")
    run_cli(project, "dim", "add", "form", "--values", "cap,built in")
    store = Store.open(project)
    set_cca(store, "mechanism.filter", "form.cap", "incompatible", "Filter needs inline path")
    set_cca(store, "mechanism.uv", "audience.parents", "tension", "Needs safety messaging")
    return project, store


def test_iter_feasible_configs_matches_generate_configs(tmp_path: Path) -> None:
    _, store = build_small_project(tmp_path)

    streamed = list(iter_feasible_configs(store))
    generated = generate_configs(store)

    assert [cfg["id"] for cfg in streamed] == [cfg["id"] for cfg in generated]
    assert len(generated) == 10
    assert all(
        not {"mechanism.filter", "form.cap"}.issubset(set(cfg["values"]))
        for cfg in generated
    )


def test_multi_part_rules_apply_to_generation_and_implicit_sampling(tmp_path: Path) -> None:
    _, store = build_small_project(tmp_path)
    rule = add_rule(
        store,
        ["mechanism.reminder", "audience.athletes", "form.built-in"],
        "This three-way combination overloads the interaction model",
    )

    assert rule["id"].startswith("rule-")
    generated = generate_configs(store)
    forbidden = {"mechanism.reminder", "audience.athletes", "form.built-in"}
    assert len(generated) == 9
    assert all(not forbidden <= set(config["values"]) for config in generated)

    sample = create_sample(store, "random", size=9, seed=123, max_attempts=100)
    assert sample["size"] == 9
    assert all(not forbidden <= set(config["values"]) for config in sample["configurations"])


def test_infer_reports_compatible_forced_and_eliminated_values(tmp_path: Path) -> None:
    _, store = build_small_project(tmp_path)
    add_rule(
        store,
        ["mechanism.reminder", "audience.athletes", "form.built-in"],
        "Three-way exclusion",
    )

    result = infer_configurations(
        store, ["mechanism.reminder", "audience.athletes"]
    )

    assert result["feasible"] is True
    assert result["matching_configurations"] == 1
    assert result["count_exact"] is True
    assert result["forced_values"]["form"] == "form.cap"
    assert result["eliminated_values"]["form"] == ["form.built-in"]

    impossible = infer_configurations(store, ["mechanism.filter", "form.cap"])
    assert impossible["feasible"] is False
    assert impossible["matching_configurations"] == 0


def test_infer_does_not_claim_eliminations_after_cap(tmp_path: Path) -> None:
    _, store = build_small_project(tmp_path)

    result = infer_configurations(store, ["audience.athletes"], max_configs=1)

    assert result["count_exact"] is False
    assert result["value_coverage_complete"] is False
    assert all(values == [] for values in result["eliminated_values"].values())


def test_model_diagnostics_reports_ritchey_quotients_and_activity(tmp_path: Path) -> None:
    _, store = build_small_project(tmp_path)
    add_rule(
        store,
        ["mechanism.reminder", "audience.athletes", "form.built-in"],
        "Three-way exclusion",
    )

    diagnostics = model_diagnostics(store)

    assert diagnostics["formal"]["parameter_blocks"] == 3
    assert diagnostics["formal"]["cca_cells"] == 16
    assert diagnostics["formal"]["incompatible_cells"] == 1
    assert diagnostics["formal"]["connectivity_quotient"] == 0.333333
    assert diagnostics["formal"]["constraint_quotient"] == 0.0625
    assert diagnostics["formal"]["theoretical_configurations"] == 12
    assert diagnostics["formal"]["feasible_configurations"] == 9
    assert diagnostics["formal"]["solution_quotient"] == 0.75
    assert diagnostics["formal"]["multi_part_rules"] == 1
    assert diagnostics["activity"]["inactive_values"] == []


def test_cca_plot_writes_triangular_svg_and_data(tmp_path: Path) -> None:
    project, _ = build_small_project(tmp_path)

    plotted = run_cli(
        project,
        "cca",
        "plot",
        "--output",
        "writeup/cca.svg",
        "--mode",
        "assessment",
    )

    output = project / "writeup" / "cca.svg"
    data = project / "writeup" / "cca.cca.json"
    assert plotted["path"] == str(output)
    assert plotted["dimensions"] == 3
    assert plotted["counts"]["incompatible"] == 1
    assert plotted["counts"]["tension"] == 1
    assert output.read_text(encoding="utf-8").startswith("<?xml")
    payload = json.loads(data.read_text(encoding="utf-8"))
    assert {item["reason"] for item in payload["judgments"]} == {
        "Filter needs inline path",
        "Needs safety messaging",
    }


def test_random_sample_is_reproducible_and_exportable(tmp_path: Path) -> None:
    project, store = build_small_project(tmp_path)

    first = create_sample(store, "random", size=4, seed=123)
    second = create_sample(store, "random", size=4, seed=123)

    assert first["id"] == second["id"]
    assert first["size"] == 4
    assert first["candidate_source"]["kind"] == "implicit-uniform"
    assert first["candidate_source"]["candidate_count"] == 4
    assert first["diagnostics"]["theoretical_count"] == 12
    assert first["diagnostics"]["implicit_space"] is True
    assert len(store.samples()) == 1
    assert run_cli(project, "status")["stats"]["samples"] == 1

    exported = run_cli(project, "sample", "export", first["id"], "--path", "assessment.json")
    payload = json.loads((project / "assessment.json").read_text(encoding="utf-8"))
    assert exported["sample"] == first["id"]
    assert payload["id"] == first["id"]


def test_implicit_random_sample_handles_ten_billion_configurations(tmp_path: Path) -> None:
    store = Store.create("huge", "Sample a huge implicit space", tmp_path)
    for index in range(10):
        add_dimension(store, f"Dimension {index}", [f"Value {value}" for value in range(10)])

    sample = create_sample(store, "random", size=25, seed=99, max_attempts=100)

    assert sample["size"] == 25
    assert sample["diagnostics"]["theoretical_count"] == 10_000_000_000
    assert sample["diagnostics"]["attempts"] == 25
    assert sample["diagnostics"]["acceptance_rate"] == 1
    assert len({config["id"] for config in sample["configurations"]}) == 25


def test_config_generation_refuses_to_write_past_cap(tmp_path: Path) -> None:
    store = Store.create("capped", "Protect materialization", tmp_path)
    for index in range(4):
        add_dimension(store, f"Dimension {index}", [f"Value {value}" for value in range(5)])

    try:
        generate_configs(store, max_configs=50)
    except ZwickyError as exc:
        assert "materialization limit of 50" in str(exc)
        assert "nothing was written" in str(exc)
    else:
        raise AssertionError("Expected the materialization cap to reject the universe")
    assert store.configs() == []


def test_coverage_sample_reports_pair_coverage(tmp_path: Path) -> None:
    project, store = build_small_project(tmp_path)

    sample = create_sample(store, "coverage", size=4, seed=7)

    assert sample["method"] == "coverage"
    assert sample["strength"] == 2
    assert sample["diagnostics"]["actual_size"] == 4
    assert sample["diagnostics"]["pair_coverage"] > 0

    listed = run_cli(project, "sample", "list")
    assert listed[0]["id"] == sample["id"]

    stats = run_cli(project, "sample", "stats", sample["id"])
    assert stats["diagnostics"]["feasible_pair_count"] >= stats["diagnostics"]["pairs_covered"]


def test_utility_assessment_builds_from_sample(tmp_path: Path) -> None:
    project, store = build_small_project(tmp_path)
    run_cli(
        project,
        "stakeholders",
        "add",
        "--name",
        "Customer",
        "--description",
        "Buyer deciding whether a configuration solves a concrete job.",
        "--kind",
        "customer",
    )
    sample = create_sample(store, "coverage", size=3, seed=11)

    assessment = run_cli(project, "utility", "build", "--sample", sample["id"], "--scale", "5")

    assert assessment["id"].startswith("utility-")
    assert assessment["type"] == "utility"
    assert assessment["scale"] == 5
    assert assessment["source"] == sample["id"]
    assert assessment["configurations"] == 3
    assert assessment["run_contract"]["owner"] == "agent"
    assert assessment["run_command"].startswith("edsl run ")
    assert "--output" in assessment["run_command"]
    assert any("utility ingest" in step for step in assessment["next_steps"])
    assessment_path = project / ".zwicky" / "utility" / "assessments" / assessment["id"]
    assert (assessment_path / "manifest.json").exists()
    assert (assessment_path / "agent_list.ep").exists()
    assert (assessment_path / "scenario_list.ep").exists()
    assert (assessment_path / "survey.ep").exists()
    assert (assessment_path / "jobs.ep").exists()
    assert "preview" not in assessment


def test_utility_assessment_shards_scenario_jobs(tmp_path: Path) -> None:
    project, store = build_small_project(tmp_path)
    run_cli(
        project,
        "stakeholders",
        "add",
        "--name",
        "Customer",
        "--description",
        "Buyer choosing a configuration.",
    )
    sample = create_sample(store, "coverage", size=3, seed=17)

    assessment = run_cli(
        project,
        "utility",
        "build",
        "--sample",
        sample["id"],
        "--rationale",
        "none",
        "--batch-size",
        "2",
    )

    assessment_path = project / ".zwicky" / "utility" / "assessments" / assessment["id"]
    assert assessment["questions"] == 1
    assert assessment["shards"] == 2
    assert assessment["expected_jobs"] == 3
    assert assessment["run_command"] is None
    assert len(assessment["run_commands"]) == 2
    assert (assessment_path / "jobs-0001.ep").exists()
    assert (assessment_path / "jobs-0002.ep").exists()


def test_utility_prompt_overrides_are_persisted_and_written_to_edsl(tmp_path: Path) -> None:
    from edsl import AgentList, Survey

    project, store = build_small_project(tmp_path)
    run_cli(
        project,
        "stakeholders",
        "add",
        "--name",
        "Customer",
        "--description",
        "Buyer choosing a weekday lunch.",
    )
    run_cli(
        project,
        "criteria",
        "add",
        "Purchase intent",
        "--question",
        "At a price of $8, how likely are you to buy this for lunch?",
    )
    sample = create_sample(store, "coverage", size=2, seed=29)
    instruction = "Evaluate each concept as a weekday lunch purchase."
    rationale_question = "What primarily explains your {criterion} score?"
    assessment = run_cli(
        project,
        "utility",
        "build",
        "--sample",
        sample["id"],
        "--criteria",
        "purchase_intent",
        "--instruction",
        instruction,
        "--rationale-question",
        rationale_question,
        "--low-label",
        "Definitely would not buy",
        "--high-label",
        "Definitely would buy",
    )

    assert assessment["prompt_settings"]["instruction"] == instruction
    assert assessment["prompt_settings"]["rationale_question"] == rationale_question
    assert assessment["prompt_settings"]["scale_labels_use_direction_defaults"] is False
    assert assessment["prompt_settings"]["resolved_criteria"] == [
        {
            "criterion_id": "purchase_intent",
            "question": "At a price of $8, how likely are you to buy this for lunch?",
            "rationale_question": "What primarily explains your Purchase intent score?",
            "low_label": "Definitely would not buy",
            "high_label": "Definitely would buy",
        }
    ]
    assessment_path = project / ".zwicky" / "utility" / "assessments" / assessment["id"]
    agents = AgentList.git.load(assessment_path / "agent_list.ep")
    survey = Survey.git.load(assessment_path / "survey.ep")
    assert agents[0].instruction == instruction
    assert survey.questions[0].question_text == (
        "At a price of $8, how likely are you to buy this for lunch?\n\n"
        "{{ config_description }}"
    )
    assert survey.questions[0].option_labels == {
        1: "Definitely would not buy",
        7: "Definitely would buy",
    }
    assert survey.questions[1].question_text == (
        "What primarily explains your Purchase intent score?\n\n"
        "{{ config_description }}"
    )


def test_utility_prompt_defaults_remain_direction_aware(tmp_path: Path) -> None:
    from edsl import Survey

    project, store = build_small_project(tmp_path)
    run_cli(project, "stakeholders", "add", "--name", "Operator", "--description", "Operator")
    run_cli(
        project,
        "criteria",
        "add",
        "Complexity",
        "--question",
        "How operationally complex is this configuration?",
        "--direction",
        "minimize",
    )
    sample = create_sample(store, "random", size=2, seed=31)
    assessment = build_utility_assessment(
        store,
        sample_ref=sample["id"],
        criterion_refs=["complexity"],
    )
    assessment_path = project / ".zwicky" / "utility" / "assessments" / assessment["id"]
    survey = Survey.git.load(assessment_path / "survey.ep")
    assert survey.questions[0].option_labels == {1: "very favorable", 7: "very unfavorable"}
    assert survey.questions[1].question_text.startswith(
        "Explain your Complexity rating. Name the main drivers and tradeoffs."
    )


def test_utility_routes_criteria_to_evaluator_panels(tmp_path: Path) -> None:
    from edsl import Jobs

    project, store = build_small_project(tmp_path)
    for name, description, kind in [
        ("Traditionalists", "Consumers who favor familiar hot dogs.", "consumer"),
        ("Adventurous diners", "Consumers seeking distinctive combinations.", "consumer"),
        ("Food-service expert", "Operator who estimates per-setup cost.", "expert"),
    ]:
        run_cli(
            project,
            "stakeholders",
            "add",
            "--name",
            name,
            "--description",
            description,
            "--kind",
            kind,
        )
    run_cli(
        project,
        "criteria",
        "add",
        "Purchase intent",
        "--question",
        "How likely would you be to purchase this?",
        "--evaluators",
        "traditionalists,adventurous-diners",
    )
    run_cli(
        project,
        "criteria",
        "add",
        "Novelty",
        "--question",
        "How distinctive is this?",
        "--evaluators",
        "traditionalists,adventurous-diners",
    )
    cost = run_cli(
        project,
        "criteria",
        "add",
        "Operational cost",
        "--question",
        "What is the relative operating cost?",
        "--direction",
        "minimize",
        "--evaluators",
        "food-service-expert",
    )
    assert cost["evaluators"] == ["food-service-expert"]

    sample = create_sample(store, "random", size=2, seed=83)
    assessment = run_cli(
        project,
        "utility",
        "build",
        "--sample",
        sample["id"],
        "--criteria",
        "purchase_intent,novelty,operational_cost",
        "--rationale",
        "none",
    )

    assert assessment["expected_jobs"] == 6
    assert assessment["expected_scores"] == 10
    assert assessment["agents"] == 3
    assert assessment["shards"] == 2
    assert len(assessment["panels"]) == 2
    by_criteria = {tuple(panel["criteria"]): panel for panel in assessment["panels"]}
    assert by_criteria[("purchase_intent", "novelty")]["evaluators"] == [
        "traditionalists",
        "adventurous-diners",
    ]
    assert by_criteria[("operational_cost",)]["evaluators"] == ["food-service-expert"]

    consumer_jobs = Jobs.git.load(by_criteria[("purchase_intent", "novelty")]["jobs"][0])
    expert_jobs = Jobs.git.load(by_criteria[("operational_cost",)]["jobs"][0])
    assert len(consumer_jobs.agents) == 2
    assert [q.question_name for q in consumer_jobs.survey.questions] == [
        "purchase_intent",
        "novelty",
    ]
    assert len(expert_jobs.agents) == 1
    assert [q.question_name for q in expert_jobs.survey.questions] == ["operational_cost"]


def test_utility_analysis_and_report_from_results(tmp_path: Path) -> None:
    project, store = build_small_project(tmp_path)
    run_cli(
        project,
        "stakeholders",
        "add",
        "--name",
        "Customer",
        "--description",
        "Buyer deciding whether a configuration solves a concrete job.",
        "--kind",
        "customer",
    )
    sample = create_sample(store, "coverage", size=2, seed=13)
    assessment = build_utility_assessment(store, sample_ref=sample["id"], scale=5)
    cfg_a, cfg_b = assessment["configuration_ids"]

    class FakeResults:
        def to_dicts(self):
            return [
                {
                    "stakeholder_name": "Customer",
                    f"utility_{cfg_a}": 5,
                    f"rationale_{cfg_a}": "Strong fit for the buyer.",
                    f"utility_{cfg_b}": 2,
                    f"rationale_{cfg_b}": "Harder to adopt.",
                }
            ]

    analyzed = analyze_utility_results(store, assessment["id"], results=FakeResults())
    analysis = json.loads(Path(analyzed["path"]).read_text(encoding="utf-8"))
    assert analysis["top_configurations"][0]["config_id"] == cfg_a
    assert analysis["top_configurations"][0]["mean_score"] == 5
    assert analysis["value_rollups"]

    template = report_template(store)
    assert template["target_file"] == "writeup/report.md"
    assert "## Stakeholder Utility Findings" in template["template"]
    assert assessment["id"] in template["template"]


def test_utility_analysis_accepts_long_scenario_rows(tmp_path: Path) -> None:
    project, store = build_small_project(tmp_path)
    run_cli(
        project,
        "stakeholders",
        "add",
        "--name",
        "Customer",
        "--description",
        "Buyer choosing a configuration.",
    )
    sample = create_sample(store, "coverage", size=2, seed=19)
    assessment = build_utility_assessment(store, sample_ref=sample["id"], scale=5, rationale="none")
    cfg_a, cfg_b = assessment["configuration_ids"]

    class FakeResults:
        def to_dicts(self):
            return [
                {
                    "scenario.config_id": cfg_a,
                    "answer.utility": 5,
                    "agent.stakeholder_name": "Customer",
                    "agent.agent_name": "customer-1",
                },
                {
                    "scenario.config_id": cfg_b,
                    "answer.utility": 2,
                    "agent.stakeholder_name": "Customer",
                    "agent.agent_name": "customer-1",
                },
            ]

    analyzed = analyze_utility_results(store, assessment["id"], results=FakeResults())
    analysis = json.loads(Path(analyzed["path"]).read_text(encoding="utf-8"))
    assessment_path = Path(analyzed["path"]).parent
    assert analysis["top_configurations"][0]["config_id"] == cfg_a
    assert analysis["completed_jobs"] == 2
    assert analysis["completion_rate"] == 1
    assert Path(analysis["ranking"]) == assessment_path / "ranking.jsonl"
    assert Path(analysis["scores"]) == assessment_path / "scores.jsonl"


def test_multi_criterion_pareto_plot_and_portfolio(tmp_path: Path) -> None:
    project, store = build_small_project(tmp_path)
    run_cli(
        project,
        "stakeholders",
        "add",
        "--name",
        "Customer",
        "--description",
        "Buyer choosing a configuration.",
    )
    run_cli(
        project,
        "criteria",
        "add",
        "Purchase intent",
        "--question",
        "How likely are you to purchase this configuration?",
    )
    run_cli(
        project,
        "criteria",
        "add",
        "Operational complexity",
        "--question",
        "How operationally complex is this configuration?",
        "--direction",
        "minimize",
    )
    sample = create_sample(store, "coverage", size=4, seed=23)
    assessment = build_utility_assessment(
        store,
        sample_ref=sample["id"],
        scale=7,
        rationale="none",
        criterion_refs=["purchase_intent", "operational_complexity"],
    )
    assert [item["id"] for item in assessment["criteria"]] == [
        "purchase_intent",
        "operational_complexity",
    ]
    assert assessment["questions"] == 2
    config_ids = assessment["configuration_ids"]
    score_pairs = [(7, 6), (6, 3), (4, 5), (5, 2)]

    class FakeResults:
        def to_dicts(self):
            return [
                {
                    "scenario.config_id": config_id,
                    "answer.purchase_intent": purchase,
                    "answer.operational_complexity": complexity,
                    "agent.stakeholder_name": "Customer",
                    "agent.agent_name": "customer-1",
                }
                for config_id, (purchase, complexity) in zip(config_ids, score_pairs)
            ]

    analyzed = analyze_utility_results(store, assessment["id"], results=FakeResults())
    analysis = json.loads(Path(analyzed["path"]).read_text(encoding="utf-8"))
    assert analysis["completed_scores"] == 8
    assert analysis["completion_rate"] == 1
    assert analysis["top_configurations"][0]["criterion_means"]

    plotted = run_cli(
        project,
        "utility",
        "plot",
        assessment["id"],
        "--type",
        "pareto",
        "--x",
        "purchase-intent",
        "--y",
        "operational-complexity",
        "--output",
        "writeup/pareto.svg",
    )
    assert plotted["frontier_count"] == 3
    assert (project / "writeup" / "pareto.svg").exists()
    assert (project / "writeup" / "pareto.pareto.json").exists()

    portfolio = run_cli(
        project,
        "utility",
        "portfolio",
        assessment["id"],
        "--criteria",
        "purchase-intent,operational-complexity",
        "--size",
        "2",
    )
    assert portfolio["size"] == 2
    assert all(item["frontier"] for item in portfolio["configurations"])


def test_decision_handoff_artifacts_cover_full_utility_loop(tmp_path: Path) -> None:
    project, store = build_small_project(tmp_path)
    for name, description in (
        ("Buyers", "Customers choosing a product."),
        ("Operators", "Operators responsible for delivery."),
    ):
        run_cli(project, "stakeholders", "add", "--name", name, "--description", description)
    run_cli(
        project,
        "criteria",
        "add",
        "Appeal",
        "--question",
        "How appealing is this configuration?",
        "--weight",
        "2",
    )
    run_cli(
        project,
        "criteria",
        "add",
        "Effort",
        "--question",
        "How much operational effort does this require?",
        "--direction",
        "minimize",
    )
    sample = create_sample(store, "coverage", size=4, seed=37)
    assessment = build_utility_assessment(
        store,
        sample_ref=sample["id"],
        criterion_refs=["appeal", "effort"],
        rationale="all",
    )
    preview = utility_preview(store, assessment["id"], examples=2)
    assert preview["expected_interviews"] == 8
    assert preview["expected_numeric_scores"] == 16
    assert len(preview["examples"]) == 2
    assert "How appealing" in preview["examples"][0]["questions"][0]["rendered_question"]
    assert Path(preview["artifact"]).exists()

    config_ids = assessment["configuration_ids"]
    buyer_scores = [(7, 5), (6, 2), (3, 1), (5, 6)]
    operator_scores = [(3, 6), (5, 2), (4, 1), (2, 7)]

    class FakeResults:
        def to_dicts(self):
            rows = []
            for stakeholder, scores in (("Buyers", buyer_scores), ("Operators", operator_scores)):
                for config_id, (appeal, effort) in zip(config_ids, scores):
                    rows.append(
                        {
                            "scenario.config_id": config_id,
                            "answer.appeal": appeal,
                            "answer.rationale_appeal": f"{stakeholder} appeal reason",
                            "answer.effort": effort,
                            "answer.rationale_effort": f"{stakeholder} effort reason",
                            "agent.stakeholder_name": stakeholder,
                            "agent.agent_name": stakeholder.lower(),
                        }
                    )
            return rows

    analyze_utility_results(store, assessment["id"], results=FakeResults())
    comparison = run_cli(
        project,
        "utility",
        "compare",
        assessment["id"],
        "--configs",
        *config_ids[:2],
    )
    assert len(comparison["configurations"]) == 2
    assert comparison["differing_dimensions"]
    assert set(comparison["configurations"][0]["stakeholder_scores"]) == {"Buyers", "Operators"}

    disagreement = run_cli(
        project,
        "utility",
        "disagreement",
        assessment["id"],
        "--limit",
        "3",
    )
    assert len(disagreement["most_divisive"]) == 3
    assert disagreement["most_divisive"][0]["stakeholder_range"] > 0

    sensitivity = weight_sensitivity(
        store,
        assessment["id"],
        ["appeal", "effort"],
        draws=200,
        seed=41,
    )
    assert math.isclose(sum(row["win_share"] for row in sensitivity["configurations"]), 1, abs_tol=1e-5)
    assert all(row["best_rank"] <= row["worst_rank"] for row in sensitivity["configurations"])

    shortlist = create_shortlist(store, assessment["id"], ["appeal", "effort"], size=2)
    assert shortlist["size"] == 2
    assert shortlist["configurations"][0]["why_included"]
    assert shortlist["configurations"][1]["minimum_distance_to_earlier_selection"] is not None
    decision_dir = project / ".zwicky" / "utility" / "assessments" / assessment["id"] / "decision"
    assert {"preview.json", "disagreement.json"}.issubset({path.name for path in decision_dir.iterdir()})
    guided = guide(store)
    handoff = guided["decision_handoff"]["assessments"][0]
    assert handoff["ready_for_report_agent"] is True
    assert handoff["next_artifact_commands"] == []
    assert len(handoff["decision_artifacts"]) == 5
