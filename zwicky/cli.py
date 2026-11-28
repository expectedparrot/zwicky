from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .core import (
    Store,
    ZwickyError,
    add_rule,
    add_criterion,
    add_dimension,
    add_stakeholder,
    add_value,
    analyze_utility_results,
    build_edsl_flow,
    build_utility_assessment,
    cca_gaps,
    config_stats,
    create_sample,
    export_sample,
    find_sample,
    generate_configs,
    guide,
    infer_configurations,
    ingest_utility_results,
    promote_config,
    model_diagnostics,
    remove_dimension,
    remove_criterion,
    remove_stakeholder,
    remove_value,
    remove_rule,
    report_guidance,
    report_template,
    sample_stats,
    select_frontier_portfolio,
    set_cca,
)
from .decision import (
    compare_configurations,
    create_shortlist,
    disagreement_analysis,
    utility_preview,
    weight_sensitivity,
)
from .methodology import cli_reference, guide_for_phase, interaction_guidance, method_brief, report_writing_guidance
from .modeling import (
    create_bayesian_sample,
    create_d_optimal_sample,
    find_model,
    fit_bayesian_model,
    model_manifests,
)
from .option_images import (
    export_option_images,
    find_option_image_set,
    ingest_option_images,
    option_image_sets,
)
from .preference import (
    analyze_preference_results,
    build_preference_assessment,
    create_preference_design,
    find_preference_assessment,
    find_preference_design,
    find_preference_model,
    fit_preference_model,
    ingest_preference_results,
)
from .presentations import find_presentation_run, ingest_presentations, presentation_runs
from .visualization import plot_cca, plot_pareto


def emit(data: Any, human: bool = False) -> None:
    if not human:
        print(json.dumps(data, indent=2, sort_keys=True))
        return
    if isinstance(data, list):
        for item in data:
            print(format_human(item))
    else:
        print(format_human(data))


def _display_value(value: Any) -> str:
    """Render a value entry that may be a plain string or a nested dict.

    Dimension values are stored as dicts (``{"id": ..., "name": ...}``); other
    objects (e.g. configs) store value ids as plain strings. Handle both so the
    ``--human`` formatter never raises on an unexpected shape.
    """
    if isinstance(value, dict):
        for key in ("name", "label", "id"):
            text = value.get(key)
            if text:
                return str(text)
        return json.dumps(value, sort_keys=True)
    return str(value)


def format_human(data: Any) -> str:
    if isinstance(data, dict):
        if "tradeoffs" in data:
            lines = []
            for key in ("id", "method", "type", "criterion", "feature_model", "acquisition", "size"):
                if key in data:
                    value = data[key]
                    if isinstance(value, dict):
                        value = value.get("name") or value.get("id") or value
                    lines.append(f"{key.replace('_', ' ').title()}: {value}")
            diagnostics = data.get("diagnostics", {})
            if diagnostics:
                lines.extend(["", "Diagnostics:"])
                lines.extend(f"- {key.replace('_', ' ')}: {value}" for key, value in diagnostics.items())
            lines.extend(["", "Tradeoffs:"])
            for key, value in data["tradeoffs"].items():
                if key == "warnings" and isinstance(value, list):
                    lines.extend(f"- warning: {warning}" for warning in value)
                elif isinstance(value, dict):
                    lines.append(f"- {key.replace('_', ' ')}:")
                    lines.extend(f"  - {nested_key.replace('_', ' ')}: {nested_value}" for nested_key, nested_value in value.items())
                else:
                    lines.append(f"- {key.replace('_', ' ')}: {value}")
            return "\n".join(lines)
        if "next_command" in data:
            guidance = data.get("guidance", {})
            lines = [
                f"Phase: {data['phase']}",
                f"Goal: {guidance.get('goal', '')}",
                f"Next: {data['next_command']}",
            ]
            interaction = data.get("interaction", {})
            if interaction.get("default_mode"):
                lines.append("")
                lines.append(f"Interaction mode: {interaction['default_mode']}")
            if interaction.get("yolo_mode"):
                lines.append(f"Yolo mode: {interaction['yolo_mode']}")
            cli = data.get("cli", {})
            if cli.get("working_directory"):
                lines.append("")
                lines.append("CLI usage:")
                lines.append(f"- {cli['working_directory']}")
            if cli.get("golden_path"):
                lines.append("- Canonical command flow:")
                lines.extend(f"  {item}" for item in cli["golden_path"])
            if cli.get("avoid"):
                lines.append("- Avoid:")
                lines.extend(f"  {item}" for item in cli["avoid"])
            if guidance.get("proposal_prompt"):
                prompt = guidance["proposal_prompt"]
                lines.append("")
                lines.append("Proposal checkpoint:")
                lines.append(f"- {prompt.get('message', '')}")
                if prompt.get("response_options"):
                    lines.append(f"- Options: {', '.join(prompt['response_options'])}")
            if guidance.get("clarifying_questions"):
                lines.append("")
                lines.append("Clarifying questions:")
                for item in guidance["clarifying_questions"]:
                    suffix = ""
                    if item.get("options"):
                        suffix = f" Options: {', '.join(item['options'])}."
                    if item.get("recommended"):
                        suffix += f" Recommended: {item['recommended']}."
                    lines.append(f"- {item['question']}{suffix}")
            if guidance.get("agent_instructions"):
                lines.append("")
                lines.append("Agent instructions:")
                lines.extend(f"- {item}" for item in guidance["agent_instructions"])
            if guidance.get("quality_checks"):
                lines.append("")
                lines.append("Quality checks:")
                lines.extend(f"- {item}" for item in guidance["quality_checks"])
            report = data.get("report_writing", {})
            if report.get("rules"):
                lines.append("")
                lines.append("Report-writing guidance:")
                lines.extend(f"- {item}" for item in report["rules"])
            return "\n".join(line for line in lines if line != "Goal: ")
        if "id" in data and "values" in data:
            mark = " *" if data.get("promising") else ""
            rendered = ", ".join(_display_value(v) for v in data["values"])
            return f"{data['id']}{mark}: {rendered}"
        if {"a", "b"}.issubset(data):
            suffix = f" ({data['verdict']})" if "verdict" in data else ""
            return f"{data['a']} <-> {data['b']}{suffix}"
        return "\n".join(f"{key}: {value}" for key, value in data.items())
    return str(data)


def values_arg(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [part.strip() for part in raw.split(",") if part.strip()]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="zwicky")
    parser.add_argument("--version", action="version", version=f"zwicky {__version__}")
    parser.add_argument(
        "-C",
        "--project",
        help="Run as if zwicky was started in the given visible project directory.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init")
    init.add_argument("name")
    init.add_argument("--problem", required=True)
    init.add_argument("--human", action="store_true")

    for name in ("guide", "next", "status"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--human", action="store_true")

    stakeholders = sub.add_parser("stakeholders")
    stakeholders_sub = stakeholders.add_subparsers(dest="stakeholders_command", required=True)
    stakeholders_add = stakeholders_sub.add_parser("add")
    stakeholders_add.add_argument("--name", required=True)
    stakeholders_add.add_argument("--description", required=True)
    stakeholders_add.add_argument("--kind", default="stakeholder")
    stakeholders_add.add_argument("--agent-list")
    stakeholders_add.add_argument("--human", action="store_true")
    stakeholders_list = stakeholders_sub.add_parser("list")
    stakeholders_list.add_argument("--human", action="store_true")
    stakeholders_rm = stakeholders_sub.add_parser("rm")
    stakeholders_rm.add_argument("name")
    stakeholders_rm.add_argument("--human", action="store_true")

    criteria = sub.add_parser("criteria")
    criteria_sub = criteria.add_subparsers(dest="criteria_command", required=True)
    criteria_add = criteria_sub.add_parser("add")
    criteria_add.add_argument("name")
    criteria_add.add_argument("--question", required=True)
    criteria_add.add_argument("--direction", choices=["maximize", "minimize"], default="maximize")
    criteria_add.add_argument("--weight", type=float, default=1.0)
    criteria_add.add_argument(
        "--evaluators",
        help="Comma-separated stakeholder ids or names assigned to this criterion; default: all.",
    )
    criteria_add.add_argument("--human", action="store_true")
    criteria_list = criteria_sub.add_parser("list")
    criteria_list.add_argument("--human", action="store_true")
    criteria_rm = criteria_sub.add_parser("rm")
    criteria_rm.add_argument("name")
    criteria_rm.add_argument("--human", action="store_true")

    dim = sub.add_parser("dim")
    dim_sub = dim.add_subparsers(dest="dim_command", required=True)
    dim_add = dim_sub.add_parser("add")
    dim_add.add_argument("name")
    dim_add.add_argument("--values", default="")
    dim_add.add_argument("--human", action="store_true")
    dim_list = dim_sub.add_parser("list")
    dim_list.add_argument("--human", action="store_true")
    dim_rm = dim_sub.add_parser("rm")
    dim_rm.add_argument("name")
    dim_rm.add_argument("--human", action="store_true")

    value = sub.add_parser("value")
    value_sub = value.add_subparsers(dest="value_command", required=True)
    value_add = value_sub.add_parser("add")
    value_add.add_argument("dim")
    value_add.add_argument("value")
    value_add.add_argument("--human", action="store_true")
    value_rm = value_sub.add_parser("rm")
    value_rm.add_argument("dim")
    value_rm.add_argument("value")
    value_rm.add_argument("--human", action="store_true")

    cca = sub.add_parser("cca")
    cca_sub = cca.add_subparsers(dest="cca_command", required=True)
    cca_set = cca_sub.add_parser("set")
    cca_set.add_argument("a")
    cca_set.add_argument("b")
    cca_set.add_argument("--verdict", required=True, choices=["incompatible", "tension", "ok"])
    cca_set.add_argument("--reason", default="")
    cca_set.add_argument("--human", action="store_true")
    cca_list = cca_sub.add_parser("list")
    cca_list.add_argument("--human", action="store_true")
    cca_gaps_cmd = cca_sub.add_parser("gaps")
    cca_gaps_cmd.add_argument("--human", action="store_true")
    cca_plot = cca_sub.add_parser("plot")
    cca_plot.add_argument("--output", required=True)
    cca_plot.add_argument("--mode", choices=["assessment", "results"], default="assessment")
    cca_plot.add_argument("--cell-size", type=float, default=0.34)
    cca_plot.add_argument("--human", action="store_true")

    rule = sub.add_parser("rule")
    rule_sub = rule.add_subparsers(dest="rule_command", required=True)
    rule_add = rule_sub.add_parser("add")
    rule_add.add_argument("--values", required=True, help="Comma-separated values that are incompatible together.")
    rule_add.add_argument("--reason", default="")
    rule_add.add_argument("--human", action="store_true")
    rule_list = rule_sub.add_parser("list")
    rule_list.add_argument("--human", action="store_true")
    rule_rm = rule_sub.add_parser("rm")
    rule_rm.add_argument("rule_id")
    rule_rm.add_argument("--human", action="store_true")

    config = sub.add_parser("config")
    config_sub = config.add_subparsers(dest="config_command", required=True)
    config_generate = config_sub.add_parser("generate")
    config_generate.add_argument("--max-configs", type=int, default=100_000)
    config_generate.add_argument("--human", action="store_true")
    config_list = config_sub.add_parser("list")
    config_list.add_argument("--promising", action="store_true")
    config_list.add_argument("--human", action="store_true")
    config_show = config_sub.add_parser("show")
    config_show.add_argument("cfg_id")
    config_show.add_argument("--human", action="store_true")
    config_promote = config_sub.add_parser("promote")
    config_promote.add_argument("cfg_id")
    config_promote.add_argument("--unpromote", action="store_true")
    config_promote.add_argument("--human", action="store_true")
    config_stats_cmd = config_sub.add_parser("stats")
    config_stats_cmd.add_argument("--human", action="store_true")
    config_infer = config_sub.add_parser("infer")
    config_infer.add_argument("--select", required=True, help="Comma-separated partial configuration values.")
    config_infer.add_argument("--max-configs", type=int, default=100_000)
    config_infer.add_argument("--human", action="store_true")

    diagnose = sub.add_parser("diagnose")
    diagnose.add_argument("--max-configs", type=int, default=100_000)
    diagnose.add_argument("--human", action="store_true")

    sample = sub.add_parser("sample")
    sample_sub = sample.add_subparsers(dest="sample_command", required=True)
    sample_create = sample_sub.add_parser("create")
    sample_create.add_argument("--method", required=True, choices=["random", "coverage", "d-optimal", "bayesian"])
    sample_create.add_argument("--size", required=True, type=int)
    sample_create.add_argument("--seed", type=int)
    sample_create.add_argument("--strength", type=int, default=2)
    sample_create.add_argument("--features", choices=["main-effects", "main-plus-pairwise"], default="main-effects")
    sample_create.add_argument("--prior-precision", type=float, default=1.0)
    sample_create.add_argument("--surrogate", help="Fitted model id required by Bayesian sampling.")
    sample_create.add_argument("--acquisition", choices=["thompson", "ucb", "uncertainty"], default="thompson")
    sample_create.add_argument("--exploration", type=float, default=1.0)
    sample_create.add_argument("--diversity", type=float, default=0.2)
    sample_create.add_argument(
        "--candidate-pool",
        type=int,
        help="Bounded implicit feasible candidate pool for coverage, D-optimal, or Bayesian selection.",
    )
    sample_create.add_argument(
        "--max-attempts",
        type=int,
        help="Maximum uniform Cartesian draws used to find feasible candidates.",
    )
    sample_create.add_argument("--human", action="store_true")
    sample_list = sample_sub.add_parser("list")
    sample_list.add_argument("--human", action="store_true")
    sample_show = sample_sub.add_parser("show")
    sample_show.add_argument("sample_id")
    sample_show.add_argument("--human", action="store_true")
    sample_stats_cmd = sample_sub.add_parser("stats")
    sample_stats_cmd.add_argument("sample_id")
    sample_stats_cmd.add_argument("--human", action="store_true")
    sample_export = sample_sub.add_parser("export")
    sample_export.add_argument("sample_id")
    sample_export.add_argument("--path", required=True)
    sample_export.add_argument("--human", action="store_true")

    model = sub.add_parser("model")
    model_sub = model.add_subparsers(dest="model_command", required=True)
    model_fit = model_sub.add_parser("fit")
    model_fit.add_argument("--assessment", required=True, nargs="+")
    model_fit.add_argument("--criterion", required=True)
    model_fit.add_argument("--features", choices=["main-effects", "main-plus-pairwise"], default="main-effects")
    model_fit.add_argument("--prior-precision", type=float, default=1.0)
    model_fit.add_argument("--prediction-pool", type=int, default=10_000)
    model_fit.add_argument("--max-attempts", type=int)
    model_fit.add_argument("--human", action="store_true")
    model_list = model_sub.add_parser("list")
    model_list.add_argument("--human", action="store_true")
    model_show = model_sub.add_parser("show")
    model_show.add_argument("model_id")
    model_show.add_argument("--human", action="store_true")

    report = sub.add_parser("report")
    report_sub = report.add_subparsers(dest="report_command", required=True)
    report_guide = report_sub.add_parser("guide")
    report_guide.add_argument("--human", action="store_true")
    report_template_cmd = report_sub.add_parser("template")
    report_template_cmd.add_argument("--human", action="store_true")

    edsl = sub.add_parser("edsl")
    edsl_sub = edsl.add_subparsers(dest="edsl_command", required=True)
    edsl_build = edsl_sub.add_parser("build")
    edsl_build.add_argument("--human", action="store_true")

    utility = sub.add_parser("utility")
    utility_sub = utility.add_subparsers(dest="utility_command", required=True)
    utility_build = utility_sub.add_parser("build")
    utility_source = utility_build.add_mutually_exclusive_group(required=True)
    utility_source.add_argument("--sample")
    utility_source.add_argument("--all-configs", action="store_true")
    utility_build.add_argument("--mode", default="rate", choices=["rate"])
    utility_build.add_argument("--scale", type=int, default=7)
    utility_build.add_argument(
        "--replicates",
        "--n",
        dest="replicates",
        type=int,
        default=1,
        help="Independent draws per stakeholder (for a within-segment consistency check).",
    )
    utility_build.add_argument(
        "--criteria",
        help="Comma-separated criterion ids or names; omit for legacy overall utility.",
    )
    utility_build.add_argument(
        "--rationale",
        choices=["none", "all"],
        default="all",
        help="Collect no rationale or a rationale for every score.",
    )
    utility_build.add_argument(
        "--batch-size",
        type=int,
        help="Maximum configurations per independently runnable EDSL jobs package.",
    )
    utility_build.add_argument(
        "--instruction",
        help="Exact shared instruction for the evaluation agents; omit for Zwicky's default.",
    )
    utility_build.add_argument(
        "--rationale-question",
        help=(
            "Exact rationale prompt placed before the configuration; "
            "{criterion} expands to the criterion name."
        ),
    )
    utility_build.add_argument(
        "--low-label",
        help="Label for the lowest scale point; omit for the direction-aware default.",
    )
    utility_build.add_argument(
        "--high-label",
        help="Label for the highest scale point; omit for the direction-aware default.",
    )
    utility_build.add_argument(
        "--presentation",
        help="Presentation run whose stored writeups replace the default configuration text.",
    )
    utility_build.add_argument("--human", action="store_true")
    utility_analyze = utility_sub.add_parser("analyze")
    utility_analyze.add_argument("assessment_id")
    utility_analyze.add_argument("--human", action="store_true")
    utility_ingest = utility_sub.add_parser("ingest")
    utility_ingest.add_argument("assessment_id")
    utility_ingest.add_argument("--results", required=True, nargs="+")
    utility_ingest.add_argument("--human", action="store_true")
    utility_plot = utility_sub.add_parser("plot")
    utility_plot.add_argument("assessment_id")
    utility_plot.add_argument("--type", choices=["pareto"], required=True)
    utility_plot.add_argument("--x", required=True)
    utility_plot.add_argument("--y", required=True)
    utility_plot.add_argument("--output", required=True)
    utility_plot.add_argument("--human", action="store_true")
    utility_portfolio = utility_sub.add_parser("portfolio")
    utility_portfolio.add_argument("assessment_id")
    utility_portfolio.add_argument("--criteria", required=True)
    utility_portfolio.add_argument("--size", required=True, type=int)
    utility_portfolio.add_argument("--human", action="store_true")
    utility_preview_cmd = utility_sub.add_parser("preview")
    utility_preview_cmd.add_argument("assessment_id")
    utility_preview_cmd.add_argument("--examples", type=int, default=2)
    utility_preview_cmd.add_argument("--output")
    utility_preview_cmd.add_argument("--human", action="store_true")
    utility_compare = utility_sub.add_parser("compare")
    utility_compare.add_argument("assessment_id")
    utility_compare.add_argument("--configs", nargs="+", required=True)
    utility_compare.add_argument("--output")
    utility_compare.add_argument("--human", action="store_true")
    utility_disagreement = utility_sub.add_parser("disagreement")
    utility_disagreement.add_argument("assessment_id")
    utility_disagreement.add_argument("--limit", type=int, default=20)
    utility_disagreement.add_argument("--output")
    utility_disagreement.add_argument("--human", action="store_true")
    utility_sensitivity = utility_sub.add_parser("sensitivity")
    utility_sensitivity.add_argument("assessment_id")
    utility_sensitivity.add_argument("--criteria")
    utility_sensitivity.add_argument("--draws", type=int, default=1000)
    utility_sensitivity.add_argument("--seed", type=int, default=123)
    utility_sensitivity.add_argument("--output")
    utility_sensitivity.add_argument("--human", action="store_true")
    utility_shortlist = utility_sub.add_parser("shortlist")
    utility_shortlist.add_argument("assessment_id")
    utility_shortlist.add_argument("--criteria", required=True)
    utility_shortlist.add_argument("--size", required=True, type=int)
    utility_shortlist.add_argument("--output")
    utility_shortlist.add_argument("--human", action="store_true")

    preference = sub.add_parser("preference")
    preference_sub = preference.add_subparsers(dest="preference_command", required=True)
    preference_design = preference_sub.add_parser("design")
    preference_source = preference_design.add_mutually_exclusive_group(required=True)
    preference_source.add_argument("--sample")
    preference_source.add_argument("--all-configs", action="store_true")
    preference_design.add_argument("--pairs", type=int, required=True)
    preference_design.add_argument("--price-levels", required=True)
    preference_design.add_argument("--evaluators")
    preference_design.add_argument("--design", choices=["balanced", "adaptive"], default="balanced")
    preference_design.add_argument("--model")
    preference_design.add_argument("--outside-option", action=argparse.BooleanOptionalAction, default=True)
    preference_design.add_argument("--seed", type=int)
    preference_design.add_argument("--candidate-pool", type=int)
    preference_design.add_argument("--human", action="store_true")
    preference_build = preference_sub.add_parser("build")
    preference_build.add_argument("design_id")
    preference_build.add_argument("--instruction")
    preference_build.add_argument("--question")
    preference_build.add_argument("--presentation")
    preference_build.add_argument("--human", action="store_true")
    preference_ingest = preference_sub.add_parser("ingest")
    preference_ingest.add_argument("assessment_id")
    preference_ingest.add_argument("--results", required=True)
    preference_ingest.add_argument("--human", action="store_true")
    preference_analyze = preference_sub.add_parser("analyze")
    preference_analyze.add_argument("assessment_id")
    preference_analyze.add_argument("--human", action="store_true")
    preference_fit = preference_sub.add_parser("fit")
    preference_fit.add_argument("assessment_id")
    preference_fit.add_argument("--features", choices=["main-effects", "main-plus-pairwise"], default="main-effects")
    preference_fit.add_argument("--prior-precision", type=float, default=1.0)
    preference_fit.add_argument("--human", action="store_true")
    preference_show = preference_sub.add_parser("show")
    preference_show.add_argument("artifact_id")
    preference_show.add_argument("--human", action="store_true")

    images = sub.add_parser("images")
    images_sub = images.add_subparsers(dest="images_command", required=True)
    images_ingest = images_sub.add_parser("ingest")
    images_ingest.add_argument("--results", required=True)
    images_ingest.add_argument("--name")
    images_ingest.add_argument("--config-field", default="scenario.config_id")
    images_ingest.add_argument("--image-field", default="answer.configuration_image")
    images_ingest.add_argument("--description-field", default="scenario.description")
    images_ingest.add_argument("--human", action="store_true")
    images_list = images_sub.add_parser("list")
    images_list.add_argument("--human", action="store_true")
    images_show = images_sub.add_parser("show")
    images_show.add_argument("image_set_id")
    images_show.add_argument("--human", action="store_true")
    images_export = images_sub.add_parser("export")
    images_export.add_argument("image_set_id")
    images_export.add_argument("--output")
    images_export.add_argument("--human", action="store_true")

    presentations = sub.add_parser("presentations")
    presentations_sub = presentations.add_subparsers(dest="presentations_command", required=True)
    presentations_ingest = presentations_sub.add_parser("ingest")
    presentations_ingest.add_argument("--results", required=True)
    presentations_ingest.add_argument("--name")
    presentations_ingest.add_argument("--config-field", default="scenario.config_id")
    presentations_ingest.add_argument("--writeup-field", default="answer.concept_writeup")
    presentations_ingest.add_argument("--title-field")
    presentations_ingest.add_argument("--description-field", default="scenario.description")
    presentations_ingest.add_argument("--human", action="store_true")
    presentations_list = presentations_sub.add_parser("list")
    presentations_list.add_argument("--human", action="store_true")
    presentations_show = presentations_sub.add_parser("show")
    presentations_show.add_argument("presentation_run_id")
    presentations_show.add_argument("--human", action="store_true")

    return parser


def normalize_project_arg(argv: list[str]) -> list[str]:
    normalized: list[str] = []
    project: str | None = None
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "-C" or arg == "--project":
            if index + 1 >= len(argv):
                normalized.append(arg)
                index += 1
                continue
            project = argv[index + 1]
            index += 2
            continue
        if arg.startswith("--project="):
            project = arg.split("=", 1)[1]
            index += 1
            continue
        normalized.append(arg)
        index += 1
    if project is None:
        return normalized
    return ["--project", project, *normalized]


def run(args: argparse.Namespace) -> Any:
    if args.command == "init":
        store = Store.create(args.name, args.problem, Path(args.project) if args.project else None)
        project_dir = str(store.workspace_path)
        return {
            "project": str(store.root),
            "project_dir": project_dir,
            "problem": args.problem,
            "next_command": f'zwicky -C "{project_dir}" guide',
        }

    if args.command in ("guide", "next"):
        try:
            store = Store.open(Path(args.project) if args.project else None)
        except ZwickyError:
            if args.project:
                raise
            setup = {"phase": "define_problem", "next_command": 'zwicky init <name> --problem "..."'}
            if args.command == "next":
                return setup
            return {
                **setup,
                "method": method_brief(),
                "cli": cli_reference(),
                "interaction": interaction_guidance(),
                "report_writing": report_writing_guidance(),
                "guidance": guide_for_phase("define_problem"),
                "stats": {
                    "dimensions": 0,
                    "values": 0,
                    "cca_judgments": 0,
                    "cca_gaps": 0,
                    "total_possible": 0,
                    "surviving": 0,
                    "promising": 0,
                    "samples": 0,
                    "criteria": 0,
                    "models": 0,
                    "utility_assessments": 0,
                },
            }
        workflow = guide(store)
        if args.command == "next":
            return {key: workflow[key] for key in ("phase", "next_command")}
        return workflow

    store = Store.open(Path(args.project) if args.project else None)
    if args.command == "status":
        return {"project": store.project(), "stats": config_stats(store)}
    if args.command == "stakeholders":
        if args.stakeholders_command == "add":
            return add_stakeholder(store, args.name, args.description, args.kind, args.agent_list)
        if args.stakeholders_command == "list":
            return store.stakeholders()
        if args.stakeholders_command == "rm":
            return remove_stakeholder(store, args.name)
    if args.command == "criteria":
        if args.criteria_command == "add":
            return add_criterion(
                store,
                args.name,
                args.question,
                args.direction,
                args.weight,
                values_arg(args.evaluators),
            )
        if args.criteria_command == "list":
            return store.criteria()
        if args.criteria_command == "rm":
            return remove_criterion(store, args.name)
    if args.command == "dim":
        if args.dim_command == "add":
            return add_dimension(store, args.name, values_arg(args.values))
        if args.dim_command == "list":
            return store.dimensions()
        if args.dim_command == "rm":
            return remove_dimension(store, args.name)
    if args.command == "value":
        if args.value_command == "add":
            return add_value(store, args.dim, args.value)
        if args.value_command == "rm":
            return remove_value(store, args.dim, args.value)
    if args.command == "cca":
        if args.cca_command == "set":
            return set_cca(store, args.a, args.b, args.verdict, args.reason)
        if args.cca_command == "list":
            return store.cca()
        if args.cca_command == "gaps":
            return cca_gaps(store)
        if args.cca_command == "plot":
            return plot_cca(store, args.output, args.mode, args.cell_size)
    if args.command == "rule":
        if args.rule_command == "add":
            return add_rule(store, values_arg(args.values), args.reason)
        if args.rule_command == "list":
            return store.rules()
        if args.rule_command == "rm":
            return remove_rule(store, args.rule_id)
    if args.command == "config":
        if args.config_command == "generate":
            return generate_configs(store, args.max_configs)
        if args.config_command == "list":
            configs = store.configs()
            if args.promising:
                configs = [cfg for cfg in configs if cfg.get("promising")]
            return configs
        if args.config_command == "show":
            for cfg in store.configs():
                if cfg["id"] == args.cfg_id:
                    return cfg
            raise ZwickyError(f"Unknown configuration: {args.cfg_id}")
        if args.config_command == "promote":
            return promote_config(store, args.cfg_id, not args.unpromote)
        if args.config_command == "stats":
            return config_stats(store)
        if args.config_command == "infer":
            return infer_configurations(store, values_arg(args.select), args.max_configs)
    if args.command == "diagnose":
        return model_diagnostics(store, args.max_configs)
    if args.command == "sample":
        if args.sample_command == "create":
            if args.method in {"random", "coverage"}:
                return create_sample(
                    store,
                    args.method,
                    args.size,
                    args.seed,
                    args.strength,
                    args.candidate_pool,
                    args.max_attempts,
                )
            if args.method == "d-optimal":
                return create_d_optimal_sample(
                    store,
                    args.size,
                    args.features,
                    args.seed,
                    args.prior_precision,
                    args.candidate_pool,
                    args.max_attempts,
                )
            if not args.surrogate:
                raise ZwickyError("Bayesian sampling requires --surrogate <model-id>")
            return create_bayesian_sample(
                store,
                args.size,
                args.surrogate,
                args.acquisition,
                args.exploration,
                args.diversity,
                args.seed,
                args.candidate_pool,
                args.max_attempts,
            )
        if args.sample_command == "list":
            return [
                {
                    "id": sample["id"],
                    "method": sample["method"],
                    "size": sample["size"],
                    "seed": sample.get("seed"),
                    "candidate_count": sample["candidate_source"]["candidate_count"],
                }
                for sample in store.samples()
            ]
        if args.sample_command == "show":
            return find_sample(store, args.sample_id)
        if args.sample_command == "stats":
            return sample_stats(store, args.sample_id)
        if args.sample_command == "export":
            return export_sample(store, args.sample_id, args.path)
    if args.command == "model":
        if args.model_command == "fit":
            return fit_bayesian_model(
                store,
                args.assessment,
                args.criterion,
                args.features,
                args.prior_precision,
                args.prediction_pool,
                args.max_attempts,
            )
        if args.model_command == "list":
            return model_manifests(store)
        if args.model_command == "show":
            return find_model(store, args.model_id)
    if args.command == "report":
        if args.report_command == "guide":
            return report_guidance(store)
        if args.report_command == "template":
            return report_template(store)
    if args.command == "edsl":
        if args.edsl_command == "build":
            return build_edsl_flow(store)
    if args.command == "utility":
        if args.utility_command == "build":
            return build_utility_assessment(
                store,
                sample_ref=args.sample,
                all_configs=args.all_configs,
                mode=args.mode,
                scale=args.scale,
                replicates=args.replicates,
                rationale=args.rationale,
                batch_size=args.batch_size,
                criterion_refs=values_arg(args.criteria),
                instruction=args.instruction,
                rationale_question=args.rationale_question,
                low_label=args.low_label,
                high_label=args.high_label,
                presentation_ref=args.presentation,
            )
        if args.utility_command == "ingest":
            return ingest_utility_results(store, args.assessment_id, args.results)
        if args.utility_command == "analyze":
            return analyze_utility_results(store, args.assessment_id)
        if args.utility_command == "plot":
            return plot_pareto(store, args.assessment_id, args.x, args.y, args.output)
        if args.utility_command == "portfolio":
            return select_frontier_portfolio(
                store, args.assessment_id, values_arg(args.criteria), args.size
            )
        if args.utility_command == "preview":
            return utility_preview(store, args.assessment_id, args.examples, args.output)
        if args.utility_command == "compare":
            return compare_configurations(store, args.assessment_id, args.configs, args.output)
        if args.utility_command == "disagreement":
            return disagreement_analysis(store, args.assessment_id, args.limit, args.output)
        if args.utility_command == "sensitivity":
            return weight_sensitivity(
                store,
                args.assessment_id,
                values_arg(args.criteria),
                args.draws,
                args.seed,
                args.output,
            )
        if args.utility_command == "shortlist":
            return create_shortlist(
                store,
                args.assessment_id,
                values_arg(args.criteria),
                args.size,
                args.output,
            )
    if args.command == "preference":
        if args.preference_command == "design":
            try:
                prices = [float(value.strip()) for value in args.price_levels.split(",") if value.strip()]
            except ValueError as exc:
                raise ZwickyError("--price-levels must be comma-separated numbers") from exc
            return create_preference_design(
                store,
                pairs=args.pairs,
                prices=prices,
                sample_ref=args.sample,
                all_configs=args.all_configs,
                design=args.design,
                evaluator_refs=values_arg(args.evaluators),
                outside_option=args.outside_option,
                seed=args.seed,
                candidate_pool=args.candidate_pool,
                model_ref=args.model,
            )
        if args.preference_command == "build":
            return build_preference_assessment(
                store, args.design_id, args.instruction, args.question, args.presentation
            )
        if args.preference_command == "ingest":
            return ingest_preference_results(store, args.assessment_id, args.results)
        if args.preference_command == "analyze":
            return analyze_preference_results(store, args.assessment_id)
        if args.preference_command == "fit":
            return fit_preference_model(store, args.assessment_id, args.features, args.prior_precision)
        if args.preference_command == "show":
            for finder in (find_preference_design, find_preference_assessment, find_preference_model):
                try:
                    return finder(store, args.artifact_id)
                except ZwickyError:
                    pass
            raise ZwickyError(f"Unknown preference artifact: {args.artifact_id}")
    if args.command == "images":
        if args.images_command == "ingest":
            return ingest_option_images(
                store,
                args.results,
                name=args.name,
                config_field=args.config_field,
                image_field=args.image_field,
                description_field=args.description_field or None,
            )
        if args.images_command == "list":
            return option_image_sets(store)
        if args.images_command == "show":
            return find_option_image_set(store, args.image_set_id)
        if args.images_command == "export":
            return export_option_images(store, args.image_set_id, args.output)
    if args.command == "presentations":
        if args.presentations_command == "ingest":
            return ingest_presentations(
                store,
                args.results,
                name=args.name,
                config_field=args.config_field,
                writeup_field=args.writeup_field,
                title_field=args.title_field,
                description_field=args.description_field or None,
            )
        if args.presentations_command == "list":
            return presentation_runs(store)
        if args.presentations_command == "show":
            return find_presentation_run(store, args.presentation_run_id)
    raise ZwickyError("Unhandled command")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(normalize_project_arg(list(argv) if argv is not None else sys.argv[1:]))
    try:
        result = run(args)
        emit(result, getattr(args, "human", False))
        return 0
    except ZwickyError as exc:
        print(f"zwicky: error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
