# Agent Guide For Zwicky

This repository contains `zwicky`, a local CLI for General Morphological
Analysis. If you are a coding agent using this package for a product, feature,
service, policy, or packaging design task, do not treat this file as the full
methodology manual. Use it only to bootstrap the workflow.

The authoritative, state-aware instructions come from:

```bash
zwicky -C <project-dir> guide
```

Call `guide` early and repeatedly. It inspects the project and returns the
current phase, the next command, quality checks, interaction guidance, and
report-writing guidance.

## Install

Assume Zwicky is installed from GitHub, not PyPI:

```bash
pip install "git+https://github.com/expectedparrot/zwicky.git"
```

For an isolated CLI install:

```bash
pipx install "git+https://github.com/expectedparrot/zwicky.git"
```

For local development from a cloned checkout:

```bash
pip install -e .
```

## When To Use Zwicky

Use Zwicky when the user needs to explore a design space with multiple
interdependent choices, such as product concepts, feature packages, service
designs, policy options, pricing/packaging alternatives, or stakeholder-specific
tradeoffs.

Zwicky is responsible for local bookkeeping and consistency:

- defining the problem
- recording dimensions and values
- recording cross-consistency judgments
- rendering auditable cross-consistency matrices
- generating feasible configurations
- creating assessment samples
- defining multi-criterion evaluation measures
- building EDSL `.ep` artifacts
- ingesting and analyzing EDSL utility results
- calculating Pareto frontiers and diverse frontier portfolios
- returning report guidance and templates

Zwicky is not responsible for:

- running EDSL jobs
- managing EDSL credentials or remote inference
- writing final reports
- deciding what the user should build without agent/user judgment

## Start Here

Initialize a project:

```bash
zwicky init <name> --problem "The decision question..."
```

Then use `-C` for subsequent commands:

```bash
zwicky -C <project-dir> guide
```

Do not run Zwicky from inside `.zwicky/`. Treat `.zwicky/` as hidden
bookkeeping that end users should not edit directly.

## Agent-Owned EDSL Boundary

When Zwicky builds EDSL artifacts, it writes `.ep` packages such as `jobs.ep`.
The calling agent should run those jobs directly in its own EDSL environment.

For utility assessments the flow is:

```bash
zwicky -C <project-dir> utility build --sample <sample-id> --scale 7
edsl run <jobs.ep> --output <results.ep>
zwicky -C <project-dir> utility ingest <utility-id> --results <results.ep>
zwicky -C <project-dir> utility analyze <utility-id>
```

After analysis, follow `zwicky guide` to create the decision handoff. The normal
sequence is:

```bash
zwicky -C <project-dir> utility preview <utility-id>
zwicky -C <project-dir> utility compare <utility-id> \
  --configs <id-a> <id-b> <id-c>
zwicky -C <project-dir> utility disagreement <utility-id>
zwicky -C <project-dir> utility sensitivity <utility-id> \
  --criteria a,b,c --draws 1000 --seed 123
zwicky -C <project-dir> utility shortlist <utility-id> \
  --criteria a,b,c --size 6
zwicky -C <project-dir> report guide
```

The artifacts are JSON files under the assessment's `decision/` directory.
Read the exact paths from `guide.decision_handoff` or
`report guide.available_evidence.decision_handoff`. Use them as evidence for
the final report: preview for study provenance, comparison for finalist concept
cards, disagreement for segment differences, sensitivity for weight stability,
and shortlist for the explained recommendation set. Zwicky does not write the
final narrative report.

Before building, inspect the exact criterion questions. The text supplied with
`criteria add --question` is the valuation prompt shown for every
configuration. Assign each criterion to the evaluator panel qualified to judge
it. Consumer preferences belong with consumer personas; cost, feasibility,
technical, legal, or operational criteria normally belong with the relevant
expert. Use `--evaluators` with comma-separated stakeholder ids or names. If it
is omitted, the criterion goes to every registered stakeholder.

Zwicky groups criteria that share an evaluator panel into one survey and writes
separate EDSL Jobs packages for different panels. Run every returned command and
ingest all Results packages together.

Zwicky provides defaults for the shared agent instruction,
rationale prompt, and scale endpoints; override them when the research design
requires specific wording:

```bash
zwicky -C <project-dir> utility build \
  --sample <sample-id> \
  --criteria purchase-intent \
  --instruction "Evaluate each concept as a weekday lunch purchase." \
  --rationale-question "What primarily explains your {criterion} score?" \
  --low-label "Definitely would not buy" \
  --high-label "Definitely would buy"
```

Treat prompt wording as part of the assessment design. Report non-default
wording, and do not compare assessment rounds as though they used an identical
instrument when their prompt settings differ. The resolved settings are stored
in the utility manifest.

For exhaustive digital-twin scoring, configurations are EDSL scenarios and
Zwicky creates one job per agent/configuration pair. Use shards when the full
space is large, and omit rationales for a cheap first-pass screen:

```bash
zwicky -C <project-dir> utility build \
  --all-configs \
  --scale 7 \
  --rationale none \
  --batch-size 250
```

Run every command returned in `run_commands`, then ingest all result packages
together or incrementally:

```bash
zwicky -C <project-dir> utility ingest <utility-id> \
  --results <results-0001.ep> <results-0002.ep>
zwicky -C <project-dir> utility analyze <utility-id>
```

Do not sample merely because the configuration count sounds large. If scoring
all feasible configurations with digital twins is affordable, prefer
`--all-configs`. Use coverage or model-aware samples when exhaustive evaluation
is genuinely too costly.

Do not assume `config generate` is a harmless counting operation. It
materializes surviving configurations in memory and `.zwicky/configs.jsonl`.
Zwicky enforces a hard cap of 100,000 and writes nothing when the requested
limit is exceeded:

```bash
zwicky -C <project-dir> config generate --max-configs 10000
```

Sampling operates on the implicit Cartesian space and does not require
`config generate`. Random sampling draws uniform Cartesian indices and rejects
incompatible configurations. Coverage, D-optimal, and Bayesian methods optimize
within a bounded implicit pool:

```bash
zwicky -C <project-dir> sample create \
  --method coverage \
  --size 100 \
  --candidate-pool 5000 \
  --max-attempts 500000 \
  --seed 123
```

Always report theoretical count, pool size, attempts, acceptance rate, and
whether the Cartesian space was exhausted. A larger candidate pool searches
more broadly but costs memory and time; rejection sampling can struggle when
the feasible region is extremely sparse.

When scoring is costly, use the adaptive loop rather than treating each sample
as unrelated:

```bash
# Information-efficient initial batch
zwicky -C <project-dir> sample create \
  --method d-optimal \
  --features main-plus-pairwise \
  --candidate-pool 10000 \
  --size 200

# After scoring and analyzing that sample
zwicky -C <project-dir> model fit \
  --assessment <utility-initial> \
  --criterion <criterion-id> \
  --features main-plus-pairwise

# Unscored parallel follow-up batch
zwicky -C <project-dir> sample create \
  --method bayesian \
  --surrogate <model-id> \
  --acquisition ucb \
  --candidate-pool 10000 \
  --exploration 1.5 \
  --diversity 0.25 \
  --size 100

# Refit after scoring the follow-up
zwicky -C <project-dir> model fit \
  --assessment <utility-initial> <utility-followup> \
  --criterion <criterion-id> \
  --features main-plus-pairwise
```

Always surface the model and acquisition tradeoffs returned by Zwicky:

- D-optimality improves estimability but may reduce intuitive pair coverage.
- Pairwise features capture more interactions but require more observations and
  rely more heavily on the prior when data are sparse.
- Thompson sampling balances exploration implicitly and varies by seed.
- UCB makes exploration explicit through `--exploration`.
- Uncertainty sampling learns the surface without pursuing predicted utility.
- Batch diversity spreads morphological choices but can sacrifice immediate
  predicted score.

Read the sample or model artifact's `tradeoffs` and `diagnostics` fields before
running the next assessment. Report feature count, rows per feature, fit error,
posterior uncertainty, coverage, and estimated exploitation cost. Do not call a
Bayesian batch optimal; describe which acquisition policy and parameter values
produced it.

Zwicky intentionally has no `edsl run`, `edsl report`, `utility run`, or
`utility report` command. The calling agent owns execution, waiting, retries,
credentials, and any UI-specific workflow.

## Cross-Consistency Visualization

After recording CCA judgments, render the block-triangular matrix:

```bash
zwicky -C <project-dir> cca plot \
  --output writeup/cca.svg \
  --mode assessment
```

Use `assessment` mode while working because it shows unassessed pairs. Use
`results` mode in reports when the reader mainly needs incompatibilities and
tensions. The SVG contains hover tooltips, and the neighboring `.cca.json`
file preserves the plotted judgments and reasons.

## Multi-Criterion And Pareto Workflow

Evaluation criteria are not morphological dimensions. Add them only after the
feasible design space has been constructed:

```bash
zwicky -C <project-dir> criteria add "Purchase intent" \
  --question "How likely are you to purchase this configuration?" \
  --direction maximize \
  --weight 2 \
  --evaluators traditionalists,adventurous-diners,health-conscious-diners

zwicky -C <project-dir> criteria add "Operational cost" \
  --question "How costly would this configuration be to prepare and serve?" \
  --direction minimize \
  --evaluators food-service-operations-expert
```

Build and analyze a criterion-based twin assessment:

```bash
zwicky -C <project-dir> utility build \
  --all-configs \
  --criteria purchase-intent,operational-cost \
  --rationale none \
  --batch-size 250

edsl run <consumer-jobs.ep> --output <consumer-results.ep>
edsl run <expert-jobs.ep> --output <expert-results.ep>
zwicky -C <project-dir> utility ingest <utility-id> \
  --results <consumer-results.ep> <expert-results.ep>
zwicky -C <project-dir> utility analyze <utility-id>
```

Weights affect the composite summary ranking. They do not affect Pareto
membership. Pareto dominance uses each criterion's raw mean and its declared
`maximize` or `minimize` direction.

Render a two-criterion frontier:

```bash
zwicky -C <project-dir> utility plot <utility-id> \
  --type pareto \
  --x purchase-intent \
  --y operational-cost \
  --output writeup/pareto.svg
```

Select a morphologically diverse portfolio from the nondominated frontier:

```bash
zwicky -C <project-dir> utility portfolio <utility-id> \
  --criteria purchase-intent,operational-cost \
  --size 8
```

Do not describe a Pareto configuration as universally optimal. Explain the
tradeoff it represents and why it belongs in the recommended portfolio.

## Reproducible Examples

The repository includes two deterministic examples that exercise CCA,
exhaustive synthetic-twin scoring, multi-criterion analysis, Pareto plots, and
frontier portfolios without remote credentials. They also exercise a D-optimal
initial batch, Bayesian surrogate fit, UCB follow-up batch, and accumulated
refit with tradeoff diagnostics:

```bash
python examples/run_demos.py --example all --output /tmp/zwicky-demos
```

Use `--example hot-dog` for a product-design example or `--example shelter` for
a policy-design example. Their synthetic scores are test fixtures for the
workflow, not empirical findings and not evidence for real decisions.

## Pairwise Preference And Price

Use pairwise preference when the evidence should be a choice between complete
configurations rather than independent ratings. Prices are numeric attributes
of the alternatives. The response options distinguish A, B, indifference, and
Neither. Indifference is modeled as a fractional 50/50 A/B observation; Neither
is an outside choice. Pass `--no-outside-option` to remove only the outside choice.

```bash
zwicky -C <project-dir> preference design --sample <sample-id> \
  --pairs 40 --price-levels 6,8,10 --evaluators buyer-panel
zwicky -C <project-dir> preference build <preference-design-id>
edsl run <jobs.ep> --output <results.ep>
zwicky -C <project-dir> preference ingest <preference-id> --results <results.ep>
zwicky -C <project-dir> preference fit <preference-id>
```

Evaluator ids refer to registered stakeholders. If a stakeholder was registered
with `--agent-list`, the job uses the agents from that imported EDSL `AgentList`.
For an uncertainty-focused follow-up, pass `--design adaptive --model
<preference-model-id>` to `preference design`.

`preference build` also writes an expanded `human_survey.ep`, with one question
per designed pair, and returns Humanize validation, preview, creation, and
response-download commands. Human responses are EDSL Results packages and use
the same `preference ingest` and `preference fit` path. Preserve respondent IDs:
the fitted output includes respondent-specific coefficients and willingness-to-
pay profiles when enough choices are available.

### Human input handoff

Treat a Humanize respondent URL as a deliberate user-input boundary:

1. Run the manifest's `humanize_create_command` and parse the JSON response.
2. Give the user `data.respondent_url`, state how many tasks it contains, and ask
   them to reply when finished.
3. End the turn. Do not poll continuously while the person is answering.
4. On their next message, run `edsl humanize responses <uuid> --output
   <responses.ep>`.
5. Run `preference ingest` and `preference fit`, inspect completion and model
   diagnostics, and explain the learned profile in visible morphological terms.
6. If the user wants greater precision, use the fitted posterior to design an
   adaptive follow-up survey and repeat the handoff.

The published Humanize survey is an external interaction surface, not a reason
to replace the conversation with dozens of one-at-a-time chat questions.

### Illustrated comparisons

When visual appearance matters, images may accompany the morphological values
and prices. Generate one canonical image per configuration, keyed by config ID,
rather than regenerating images per pair. EDSL `QuestionImageGeneration` returns
image `FileStore` answers. Put two FileStores in each comparison Scenario and
reference them as `{{ scenario.image_a }}` and `{{ scenario.image_b }}`. This
works for both vision-capable models and Humanize; do not convert them to data
URLs. Humanize extracts each FileStore placeholder into a sibling image block,
so raw HTML wrappers and Markdown table cells will not control their layout.
For a side-by-side survey, keep the question segments in the order heading,
image A, description A, image B, description B, then apply the responsive grid
in `examples/humanize_image_comparison.css`. The complete working builder is
`examples/build_image_preference_humanize.py`. Keep camera, background, scale,
and prompt template fixed across configurations; retain a text-only version
when presentation effects need to be measured.

After an image-generation job completes, register its outputs with Zwicky:

```bash
zwicky -C <project-dir> images ingest --results <image-results.ep> \
  --name "Option renders"
zwicky -C <project-dir> images list
```

This stores unique image bytes under `.zwicky/images/assets/`, option mappings
in `.zwicky/images/images.jsonl`, and the original EDSL Results under
`.zwicky/images/runs/<image-run-id>/`. Use `zwicky images export <image-run-id>`
to create a native `ScenarioList.ep` for downstream work. Exports are derived
artifacts; do not copy base64 values into project JSON.

Generated names, descriptions, and writeups should also be registered rather
than left only in an EDSL Results file:

```bash
zwicky -C <project-dir> presentations ingest \
  --results <writeup-results.ep> --name "Concept writeups"
zwicky -C <project-dir> utility build --sample <sample-id> \
  --presentation <presentation-run-id>
```

`preference build` accepts the same `--presentation` option. Zwicky validates
coverage and records the presentation run in the assessment manifest, making
the exact evaluation stimulus auditable.

## Report Boundary

Zwicky does not generate final reports. Ask it for structure:

```bash
zwicky -C <project-dir> report guide
zwicky -C <project-dir> report template
```

Then write the final report in the calling agent's output structure. In an EP
agent study, that is normally:

```text
writeup/report.md
```

The final report should explain the context and methodology for a reader with no
prior exposure to the project. Use Zwicky IDs as audit references, not as the
main narrative. When criterion results exist, report raw criterion tradeoffs,
the Pareto frontier, and the rationale for portfolio selection rather than only
the weighted composite ranking.

## Path Guardrails

Prefer absolute paths or `-C <project-dir>` in all commands. This prevents
failures when parallel tool calls or subprocesses use different working
directories.

Good:

```bash
zwicky -C /tmp/chili-demo guide
zwicky -C /tmp/chili-demo utility ingest utility-123 --results /tmp/chili-demo/.zwicky/utility/assessments/utility-123/results.ep
```

Avoid:

```bash
cd /tmp/chili-demo/.zwicky
zwicky guide
```
