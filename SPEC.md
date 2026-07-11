# zwicky

A bookkeeping and consistency engine for **General Morphological Analysis** (Fritz
Zwicky's method). It records a morphological box, enforces cross-consistency, and
generates the pruned set of internally consistent configurations.

`zwicky` is designed to be **driven by an AI agent**: JSON output by default,
stateless commands that read and write a plain-text store, and a `guide` command
that acts as a step-by-step coach through the method. It is pure standard library —
no external dependencies, no network, fully offline and testable.

Scope is deliberately narrow: `zwicky` owns the *construction and consistency*
side of morphological analysis. What happens to the promising configurations
afterward (evaluation, scoring, simulation) is out of scope.

Sampling sits at this boundary. `zwicky` can prepare an assessment plan by
selecting feasible configurations that another person, model, survey, or
experiment should evaluate, but the utility judgments remain downstream.

## The method, and how the commands map to it

1. **Define the problem** — `zwicky init <name> --problem "..."`
2. **Identify dimensions (parameters)** — `zwicky dim add`
3. **Assign values to each** — supplied with `dim add`, or `zwicky value add`
4. **Cross-consistency assessment** — `zwicky cca set A B --verdict incompatible`
5. **Generate the surviving configurations** — `zwicky config generate`
6. **Create an assessment sample** — `zwicky sample create --method coverage --size 30`
7. **Select the promising ones** — `zwicky config promote`
8. **Evaluate stakeholder perspectives** — `zwicky stakeholders add ...`, then `zwicky edsl build`
9. **Compile a report** — `zwicky report memo --path memo.md`

At any point, `zwicky guide` inspects the project and tells you which phase you're
in and the exact next command to run.

For agent-driven work, `guide` also returns an interaction protocol. By default,
agents should ask a few yes/no or multiple-choice clarifying questions, present
proposed dimensions and proposed eliminations for review, and only proceed
without checkpoints when the user explicitly authorizes "yolo mode". The same
response includes report-writing guidance: client-facing reports should describe
the approach rather than the internal tool name, separate assumptions from
judgments, preserve elimination reasons, and end with validation steps.

## Storage

A project is a visible workspace directory `<name>/` containing a hidden
bookkeeping directory `.zwicky/`:

- `.zwicky/project.json` — name, problem statement, status (rewritten wholesale)
- `.zwicky/dimensions.json` — the box: parameters and their values (rewritten wholesale)
- `.zwicky/cca.jsonl` — one cross-consistency judgment per line (append-mostly)
- `.zwicky/configs.jsonl` — the surviving configurations (rewritten on generate)
- `.zwicky/samples.jsonl` — reproducible assessment plans sampled from feasible configurations
- `.zwicky/stakeholders.json` — registered stakeholder names, kinds, descriptions, and optional AgentList references
- `.zwicky/edsl/*.ep` — git-backed EDSL packages for stakeholder evaluation artifacts
- `.zwicky/utility/assessments/*` — git-backed EDSL packages, results, and analysis for configuration utility assessments

The `.zwicky/` files are git-diffable for auditability, but they are internal
bookkeeping files. End users should normally interact through the CLI. Reports
and other client-facing outputs belong in the visible project directory.

## The one real algorithm

`config generate` streams the Cartesian product of all dimensions' values with
early pruning: a partial configuration is abandoned as soon as it contains a
value-pair marked `incompatible`. A configuration's ID is a content hash of its
value set, so IDs are stable and `promising` flags survive regeneration.
Verdicts:

- `incompatible` — prunes any config containing the pair
- `tension` — recorded as a soft warning; does **not** prune
- `ok` — explicitly consistent

Only cross-dimension pairs matter (values within one dimension are mutually
exclusive and never combined), which is what `cca gaps` reports against.

## Command reference

```
zwicky init <name> --problem "..."
zwicky guide                      # next action (the coach)
zwicky status                     # one-glance state

zwicky stakeholders add --name "Customers" --description "..." [--kind customer]
zwicky stakeholders list
zwicky stakeholders rm <name>

zwicky dim add <name> --values a,b,c
zwicky dim list
zwicky dim rm <name>

zwicky value add <dim> <value>
zwicky value rm  <dim> <value>

zwicky cca set <valA> <valB> --verdict incompatible|tension|ok --reason "..."
zwicky cca list
zwicky cca gaps                   # unjudged cross-dimension pairs

zwicky config generate
zwicky config list [--promising]
zwicky config show <cfg_id>
zwicky config promote <cfg_id> [--unpromote]
zwicky config stats

zwicky sample create --method random --size <n> [--seed <seed>]
zwicky sample create --method coverage --size <n> [--strength 2] [--seed <seed>]
zwicky sample list
zwicky sample show <sample-id>
zwicky sample stats <sample-id>
zwicky sample export <sample-id> --path assessment.json

zwicky report html [--path report.html]
zwicky report memo [--path memo.md]

zwicky edsl build
zwicky edsl run [--model <model-name>]
zwicky edsl report [--path stakeholder-results.html]

zwicky utility build --sample <sample-id> [--scale 7]
zwicky utility build --all-configs [--scale 7]
zwicky utility ingest <utility-id> --results <results.ep>
zwicky utility run <utility-id> [--model <model-name>]
zwicky utility analyze <utility-id>
zwicky utility report <utility-id> [--path utility-results.html]
```

All commands emit JSON by default; add `--human` for readable text. Values can be
referenced by full id (`mechanism.uv-light`), by `dim.value` slug form, or by a
bare name when unambiguous.

`report html` writes a standalone HTML audit artifact containing the problem
statement, dimensions, CCA judgments, promoted configurations, validation notes,
and report-writing guidance.

`report memo` writes an editable Markdown decision memo scaffold. It is
recommendation-first, gives promoted configurations concept names, includes
rationale placeholders, carries forward tensions as risks, and ends with
validation steps and open questions. It is intended to support an agent or human
in writing polished client-facing prose, not to replace domain judgment.

Relative paths are resolved inside the visible project directory.

## Assessment samples

`config` is the feasible universe. `sample` is a reproducible assessment plan
drawn from that universe. Samples are not scores and do not estimate utility.
They select internally consistent configurations for downstream assessment.

Initial methods:

- `random` — deterministic random selection from feasible configurations.
- `coverage` — greedy selection that covers cross-dimension value pairs, with
  strength 2 currently supported.

Each sample records method, requested size, actual size, seed, candidate source,
coverage diagnostics, and selected configurations. `sample export` writes the
manifest to a visible JSON file for downstream evaluators.

## EDSL stakeholder evaluation

Stakeholders can be registered as individual people, customer segments, internal
teams, or other relevant perspectives. A stakeholder can also reference an
existing EDSL `AgentList` package with `--agent-list`, allowing a stakeholder to
be a population of digital twins rather than one generated persona.

`zwicky edsl build` converts registered stakeholders into an EDSL `AgentList`,
creates a `ScenarioList` describing the dimensions and levels, creates a survey
containing `QuestionRank` questions for each dimension plus free-text reason
questions, and saves a `Jobs` package that combines the survey and stakeholder
agent list.

The EDSL objects are saved with EDSL's git-backed `.ep` package format using
`object.git.save(...)`, not the JSON gzip serializer. The generated artifacts
live under `.zwicky/edsl/` and are intended to be run by an EDSL workflow. The
rankings and reasons should be treated as stakeholder perspective evidence that
can inform level redesign, stakeholder-agent redesign, and later
recommendations.

`zwicky edsl run` loads `.env` from the visible project directory, shells out to
the EDSL CLI as `edsl run .zwicky/edsl/jobs.ep --output .zwicky/edsl/results.ep`,
saves `results.ep` with the same git-backed `.ep` format, and writes a visible
`stakeholder-results.html` summary.

`zwicky edsl report` regenerates the visible stakeholder ranking HTML from an
existing `results.ep` without rerunning the survey. The report shows a
stakeholder-by-dimension ranking matrix, first-choice summary, and rationale
cards.

## Configuration utility evaluation

`zwicky utility` evaluates complete feasible configurations with registered
stakeholders or imported EDSL AgentLists. The first supported mode is `rate`:
each stakeholder agent rates each sampled or generated configuration on a
numeric utility scale and provides a rationale.

`zwicky utility build --sample <sample-id>` creates a utility assessment under
`.zwicky/utility/assessments/<utility-id>/`. `--all-configs` uses every
generated feasible configuration instead of a sample. The build result includes
a `run_command` such as `edsl run <jobs.ep> --output <results.ep>`.

The primary execution boundary is agent-owned: the driving agent runs the
returned EDSL command directly in the environment where credentials, remote
inference choices, waiting, retries, and UI-specific workflows are already
managed. After EDSL writes `results.ep`, the agent calls `zwicky utility ingest
<utility-id> --results <results.ep>` so Zwicky can analyze and report the
results. `zwicky utility run` remains a convenience wrapper for simple cases,
but agents should prefer direct EDSL execution.

Each assessment stores:

- `manifest.json` — assessment id, source, scale, stakeholders, and paths
- `agent_list.ep` — combined stakeholder/digital-twin agent list
- `scenario_list.ep` — sampled or full configurations for auditability
- `survey.ep` — EDSL survey with utility rating and rationale questions
- `jobs.ep` — EDSL jobs package
- `results.ep` — EDSL results saved by the driving agent and recorded with `utility ingest`
- `analysis.json` — built-in Zwicky analysis after `utility analyze`

`zwicky utility analyze` summarizes mean utility by configuration,
stakeholder-specific top configurations, and value-level rollups. `zwicky
utility report` writes a visible HTML report with top configurations, scores,
rationales, and rollups.

## Install

```
pip install -e .
```

Then `zwicky` is on your path. Or run without installing: `python -m zwicky ...`.
