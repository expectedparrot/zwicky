# zwicky

`zwicky` is an MIT-licensed, offline command-line tool for General Morphological
Analysis: define a problem, create a morphological box, record cross-consistency
judgments, and generate the internally consistent product or feature
configurations that survive.

It is designed to be driven by people or AI agents:

- JSON output by default
- plain-text project stores that are easy to diff
- stateless commands that read and write local files
- no runtime dependencies
- no network access

## Install

```bash
pip install -e .
```

Or run without installing:

```bash
python -m zwicky init bottle --problem "Design a smart water bottle"
```

## Quick Start

```bash
zwicky init bottle --problem "Design a smart water bottle"

zwicky -C bottle dim add mechanism --values "uv light,filter,reminder"
zwicky -C bottle dim add user --values "athletes,office workers,parents"
zwicky -C bottle dim add form --values "cap module,built in,clip on"

zwicky -C bottle cca set mechanism.uv-light user.parents --verdict tension --reason "Safety messaging must be explicit"
zwicky -C bottle cca set mechanism.filter form.clip-on --verdict incompatible --reason "Filter needs inline water path"

zwicky -C bottle config generate
zwicky -C bottle sample create --method coverage --size 4 --seed 123
zwicky -C bottle config list --human
zwicky -C bottle config stats
```

## Commands

```text
zwicky [-C <project-dir>] <command> ...

zwicky init <name> --problem "..."
zwicky -C <project-dir> guide
zwicky -C <project-dir> status

zwicky -C <project-dir> stakeholders add --name "Customers" --description "..." [--kind customer]
zwicky -C <project-dir> stakeholders list
zwicky -C <project-dir> stakeholders rm <name>

zwicky -C <project-dir> dim add <name> --values a,b,c
zwicky -C <project-dir> dim list
zwicky -C <project-dir> dim rm <name>

zwicky -C <project-dir> value add <dim> <value>
zwicky -C <project-dir> value rm  <dim> <value>

zwicky -C <project-dir> cca set <valA> <valB> --verdict incompatible|tension|ok --reason "..."
zwicky -C <project-dir> cca list
zwicky -C <project-dir> cca gaps

zwicky -C <project-dir> config generate
zwicky -C <project-dir> config list [--promising]
zwicky -C <project-dir> config show <cfg_id>
zwicky -C <project-dir> config promote <cfg_id> [--unpromote]
zwicky -C <project-dir> config stats

zwicky -C <project-dir> sample create --method random --size <n> [--seed <seed>]
zwicky -C <project-dir> sample create --method coverage --size <n> [--strength 2] [--seed <seed>]
zwicky -C <project-dir> sample list
zwicky -C <project-dir> sample show <sample-id>
zwicky -C <project-dir> sample stats <sample-id>
zwicky -C <project-dir> sample export <sample-id> --path assessment.json

zwicky -C <project-dir> report html [--path report.html]
zwicky -C <project-dir> report memo [--path memo.md]

zwicky -C <project-dir> edsl build
zwicky -C <project-dir> edsl run [--model <model-name>]
zwicky -C <project-dir> edsl report [--path stakeholder-results.html]

zwicky -C <project-dir> utility build --sample <sample-id> [--scale 7]
zwicky -C <project-dir> utility build --all-configs [--scale 7]
zwicky -C <project-dir> utility ingest <utility-id> --results <results.ep>
zwicky -C <project-dir> utility run <utility-id> [--model <model-name>]
zwicky -C <project-dir> utility analyze <utility-id>
zwicky -C <project-dir> utility report <utility-id> [--path utility-results.html]
```

All commands emit JSON unless `--human` is supplied.

After `zwicky init`, prefer `zwicky -C <project-dir> ...` for later commands.
This avoids path mistakes in agents that run parallel shell calls from changing
working directories. Do not run commands from inside `.zwicky/`, and do not use
legacy command shapes such as `zwicky add-dim`; the supported form is
`zwicky dim add`.

## Agent Guidance

`zwicky guide` is more than a command suggester. It returns:

- the current methodological phase
- the next command to run
- a short General Morphological Analysis brief
- phase-specific agent instructions
- quality checks for the current phase
- references for deeper background

Example:

```bash
zwicky guide --human
```

The guidance emphasizes the core discipline of the method: build the design
space first, judge cross-consistency second, and only then evaluate which
surviving configurations are promising.

The guide also includes collaboration rules for agent use:

- ask a small number of yes/no or multiple-choice clarifying questions before
  mutating the project
- present proposed dimensions, values, and eliminations for user approval
- proceed with reasonable assumptions only when the user explicitly authorizes
  "yolo mode"
- write client-facing reports as structured design-space exploration, avoiding
  internal tool names and preserving assumptions, eliminations, tensions, and
  validation steps

## Reports

Compile the current project into either an audit report or a decision memo:

```bash
zwicky report html --path report.html
zwicky report memo --path memo.md
```

`report html` writes a standalone audit artifact with the decision question,
dimensions, compatibility judgments, promoted configurations, validation notes,
and report-writing guidance.

`report memo` writes an editable Markdown decision memo scaffold. It is
recommendation-first, gives promoted configurations concept names, includes
rationale placeholders, carries forward tensions as risks, and ends with
validation steps and open questions. It is intended to be polished by an agent or
human with domain judgment.

Relative paths are written inside the visible project directory.

## Assessment Samples

`config generate` defines the feasible universe. `sample create` draws a
reproducible assessment plan from that universe for a person, model, survey, or
experiment to evaluate later.

```bash
zwicky -C bottle sample create --method random --size 20 --seed 123
zwicky -C bottle sample create --method coverage --size 20 --strength 2 --seed 123
```

The `random` method selects feasible configurations with a deterministic seed.
The `coverage` method greedily selects configurations that cover as many
cross-dimension value pairs as possible. Samples report value coverage,
pairwise coverage, candidate count, and actual size. They do not score or rank
the configurations.

Export a sample for downstream assessment:

```bash
zwicky -C bottle sample export sample-a1b2c3d4 --path assessment.json
```

## Stakeholder Evaluation With EDSL

Register stakeholders whose perspectives should be used to evaluate the levels
inside each dimension:

```bash
zwicky stakeholders add \
  --name "Small business customer" \
  --description "A time-constrained buyer comparing agent packages for concrete work outcomes." \
  --kind "customer segment"

zwicky stakeholders add \
  --name "Internal engineering" \
  --description "The team responsible for supportability, implementation effort, and quality controls." \
  --kind "internal team"
```

Stakeholders can also be backed by an existing EDSL `AgentList` package:

```bash
zwicky stakeholders add \
  --name "Customer twins" \
  --description "A population of modeled buyers for utility assessment." \
  --kind "customer population" \
  --agent-list customer_twins.agent_list.ep
```

Then build EDSL artifacts:

```bash
zwicky edsl build
```

This creates git-backed EDSL `.ep` packages under `.zwicky/edsl/`:

- `agent_list.ep`: an EDSL `AgentList` built from registered stakeholders
- `scenario_list.ep`: one scenario per dimension, carrying level names and context
- `survey.ep`: an EDSL survey with `QuestionRank` questions for each dimension and free-text reason questions
- `jobs.ep`: an EDSL `Jobs` package combining the survey and stakeholder agent list
- `manifest.json`: paths and next steps

It also writes `stakeholder-perspectives.html` in the visible project directory
as a scaffold for presenting perspectives. Use the EDSL results as perspective
evidence, not as automatic decisions; the reasons are usually more useful than
the rank order alone.

To run the survey with EDSL:

```bash
zwicky edsl run
```

`edsl run` loads `.env` from the visible project directory, shells out to the
EDSL CLI with the saved `jobs.ep` package, saves `results.ep` under
`.zwicky/edsl/`, and writes `stakeholder-results.html`.

`edsl report` regenerates `stakeholder-results.html` from an existing
`results.ep` without rerunning the survey. The HTML shows a stakeholder by
dimension ranking matrix, first-choice summary, and rationale cards.

## Configuration Utility With EDSL

`zwicky utility` evaluates complete feasible configurations. It uses registered
stakeholders or imported EDSL AgentLists as digital twins, builds an EDSL survey
over either a sample or the full generated configuration set, and asks each
agent to rate each configuration on a utility scale with rationale text.

```bash
zwicky utility build --sample sample-a1b2c3d4 --scale 7
edsl run /path/to/jobs.ep --output /path/to/results.ep
zwicky utility ingest utility-a1b2c3d4 --results /path/to/results.ep
zwicky utility analyze utility-a1b2c3d4
zwicky utility report utility-a1b2c3d4 --path utility-results.html
```

`utility build` returns the exact `edsl run ... --output ...` command and the
expected `results.ep` path. The driving agent should normally run EDSL directly,
because that agent owns credentials, remote inference mode, waiting, retries,
and any UI-specific workflow. `zwicky utility run` remains as a convenience
wrapper for simple local use, but it is not the primary integration boundary.

Utility artifacts are stored under
`.zwicky/utility/assessments/<utility-id>/`:

- `agent_list.ep`: the stakeholder/digital-twin agents used for the assessment
- `scenario_list.ep`: the sampled or full configurations being assessed
- `survey.ep`: rating and rationale questions for complete configurations
- `jobs.ep`: the EDSL jobs package to run
- `results.ep`: saved by the agent's EDSL run and recorded with `utility ingest`
- `analysis.json`: top configurations, stakeholder summaries, and value rollups

The visible `utility-results.html` report shows top-rated configurations,
stakeholder-specific scores and rationales, and value-level utility rollups.

## Store Format

A project is a visible workspace directory named `<name>/`. Internal bookkeeping
is stored under `<name>/.zwicky/`:

- `project.json`: name, problem statement, status
- `dimensions.json`: dimensions and values
- `cca.jsonl`: one cross-consistency judgment per line
- `configs.jsonl`: generated surviving configurations
- `samples.jsonl`: reproducible assessment plans sampled from feasible configurations
- `stakeholders.json`: registered stakeholders and optional AgentList references
- `utility/assessments/*`: EDSL-backed configuration utility assessments

End users should not normally edit `.zwicky/` by hand. Reports and other
client-facing outputs are written in the visible project workspace.

Value references can use full IDs such as `mechanism.uv-light`, or bare value
names when unambiguous.
