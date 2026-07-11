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
    ingest_utility_results,
    promote_config,
    report_edsl_results,
    render_utility_report,
    remove_dimension,
    remove_stakeholder,
    remove_value,
    render_html_report,
    render_memo_report,
    run_edsl_flow,
    run_utility_assessment,
    sample_stats,
    set_cca,
)
from .methodology import cli_reference, guide_for_phase, interaction_guidance, method_brief, report_writing_guidance


def emit(data: Any, human: bool = False) -> None:
    if not human:
        print(json.dumps(data, indent=2, sort_keys=True))
        return
    if isinstance(data, list):
        for item in data:
            print(format_human(item))
    else:
        print(format_human(data))


def format_human(data: Any) -> str:
    if isinstance(data, dict):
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
            return f"{data['id']}{mark}: {', '.join(data['values'])}"
        if {"a", "b"}.issubset(data):
            suffix = f" ({data['verdict']})" if "verdict" in data else ""
            return f"{data['a']} <-> {data['b']}{suffix}"
        if data.get("format") in {"html", "memo"} and "path" in data:
            return f"{data['format'].upper()} report written: {data['path']}"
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

    for name in ("guide", "status"):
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

    config = sub.add_parser("config")
    config_sub = config.add_subparsers(dest="config_command", required=True)
    config_generate = config_sub.add_parser("generate")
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

    sample = sub.add_parser("sample")
    sample_sub = sample.add_subparsers(dest="sample_command", required=True)
    sample_create = sample_sub.add_parser("create")
    sample_create.add_argument("--method", required=True, choices=["random", "coverage"])
    sample_create.add_argument("--size", required=True, type=int)
    sample_create.add_argument("--seed", type=int)
    sample_create.add_argument("--strength", type=int, default=2)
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

    report = sub.add_parser("report")
    report_sub = report.add_subparsers(dest="report_command", required=True)
    report_html = report_sub.add_parser("html")
    report_html.add_argument("--path", default="report.html")
    report_html.add_argument("--human", action="store_true")
    report_memo = report_sub.add_parser("memo")
    report_memo.add_argument("--path", default="memo.md")
    report_memo.add_argument("--human", action="store_true")

    edsl = sub.add_parser("edsl")
    edsl_sub = edsl.add_subparsers(dest="edsl_command", required=True)
    edsl_build = edsl_sub.add_parser("build")
    edsl_build.add_argument("--human", action="store_true")
    edsl_run = edsl_sub.add_parser("run")
    edsl_run.add_argument("--model")
    edsl_run.add_argument("--human", action="store_true")
    edsl_report = edsl_sub.add_parser("report")
    edsl_report.add_argument("--path", default="stakeholder-results.html")
    edsl_report.add_argument("--human", action="store_true")

    utility = sub.add_parser("utility")
    utility_sub = utility.add_subparsers(dest="utility_command", required=True)
    utility_build = utility_sub.add_parser("build")
    utility_source = utility_build.add_mutually_exclusive_group(required=True)
    utility_source.add_argument("--sample")
    utility_source.add_argument("--all-configs", action="store_true")
    utility_build.add_argument("--mode", default="rate", choices=["rate"])
    utility_build.add_argument("--scale", type=int, default=7)
    utility_build.add_argument("--human", action="store_true")
    utility_run = utility_sub.add_parser("run")
    utility_run.add_argument("assessment_id")
    utility_run.add_argument("--model")
    utility_run.add_argument("--human", action="store_true")
    utility_analyze = utility_sub.add_parser("analyze")
    utility_analyze.add_argument("assessment_id")
    utility_analyze.add_argument("--human", action="store_true")
    utility_ingest = utility_sub.add_parser("ingest")
    utility_ingest.add_argument("assessment_id")
    utility_ingest.add_argument("--results", required=True)
    utility_ingest.add_argument("--human", action="store_true")
    utility_report = utility_sub.add_parser("report")
    utility_report.add_argument("assessment_id")
    utility_report.add_argument("--path", default="utility-results.html")
    utility_report.add_argument("--human", action="store_true")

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

    if args.command == "guide":
        try:
            store = Store.open(Path(args.project) if args.project else None)
        except ZwickyError:
            if args.project:
                raise
            return {
                "phase": "define_problem",
                "next_command": 'zwicky init <name> --problem "..."',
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
                    "utility_assessments": 0,
                },
            }
        return guide(store)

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
    if args.command == "config":
        if args.config_command == "generate":
            return generate_configs(store)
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
    if args.command == "sample":
        if args.sample_command == "create":
            return create_sample(store, args.method, args.size, args.seed, args.strength)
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
    if args.command == "report":
        if args.report_command == "html":
            return render_html_report(store, args.path)
        if args.report_command == "memo":
            return render_memo_report(store, args.path)
    if args.command == "edsl":
        if args.edsl_command == "build":
            return build_edsl_flow(store)
        if args.edsl_command == "run":
            return run_edsl_flow(store, args.model)
        if args.edsl_command == "report":
            return report_edsl_results(store, args.path)
    if args.command == "utility":
        if args.utility_command == "build":
            return build_utility_assessment(
                store,
                sample_ref=args.sample,
                all_configs=args.all_configs,
                mode=args.mode,
                scale=args.scale,
            )
        if args.utility_command == "run":
            return run_utility_assessment(store, args.assessment_id, args.model)
        if args.utility_command == "ingest":
            return ingest_utility_results(store, args.assessment_id, args.results)
        if args.utility_command == "analyze":
            return analyze_utility_results(store, args.assessment_id)
        if args.utility_command == "report":
            return render_utility_report(store, args.assessment_id, args.path)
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
