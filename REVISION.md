# Zwicky Revision Plan

## Current Status

Utility assessment prompts are configurable without giving up smart defaults.
`criteria add --question` remains the exact criterion prompt, while `utility
build` accepts overrides for the shared agent instruction, rationale question,
and low/high scale labels. Resolved settings are stored in the manifest and
included in the assessment ID.

Analyzed assessments now produce a structured decision handoff without writing
the final report. Preview, comparison, disagreement, weight-sensitivity, and
explained-shortlist commands persist JSON evidence under each assessment and
are surfaced by `zwicky guide` and `zwicky report guide` for the downstream
report-writing agent.

The sampling foundation, model-aware design, and first adaptive evaluation loop
are implemented. Zwicky now supports categorical main-effects and
main-plus-pairwise features, regularized greedy D-optimal initial samples,
criterion-specific Bayesian linear surrogates, pooled refits across multiple
utility assessments, and unscored follow-up batches using Thompson sampling,
UCB, or uncertainty sampling. Artifacts explicitly report coverage and
information tradeoffs, feature count, rows per feature, prior influence, fit
error, posterior uncertainty, exploration, diversity, and estimated
exploitation cost.

Configuration materialization is capped at 100,000 records. Random sampling
draws uniform mixed-radix Cartesian indices and rejects incompatible choices,
so it does not enumerate the universe. Coverage, D-optimal, Bayesian, and model
prediction workflows use bounded implicit candidate pools with attempt and
acceptance diagnostics.

Future extensions may add exchange improvement, nonlinear/combinatorial
surrogates, expected improvement, and Pareto-aware acquisition.

## Boundary

Zwicky should remain a small, auditable consistency engine. It constructs a
structured design space, records cross-consistency judgments, generates feasible
configurations, and prepares assessment plans for downstream evaluators.

The next extension should not make Zwicky estimate utility. Instead:

> Zwicky constructs an efficient assessment plan: a selected subset of feasible
> configurations that another person, model, survey, or experiment will assess.

## Sampling Artifact

Add a first-class `sample` artifact distinct from complete configuration
generation.

Examples:

```bash
zwicky -C <project> sample create --method random --size 40 --seed 123
zwicky -C <project> sample create --method coverage --size 30 --strength 2 --seed 123
zwicky -C <project> sample list
zwicky -C <project> sample show <sample-id>
zwicky -C <project> sample stats <sample-id>
zwicky -C <project> sample export <sample-id> --path assessment.json
```

A sample is a reproducible assessment plan. It records method, size, seed,
candidate source, diagnostics, and the selected configuration IDs plus values.

## Implementation Sequence

### First Release: Sampling Foundation

- Extract `iter_feasible_configs(store)`.
- Use early pruning so impossible partial configurations are abandoned before
  full Cartesian products are materialized.
- Keep `config generate` behavior the same externally, but make it consume the
  iterator.
- Add `sample create --method random`.
- Add `sample create --method coverage --strength 2`.
- Store immutable sample manifests under `.zwicky`.
- Report value coverage and cross-dimension pair coverage.
- Add direct sampling tests plus CLI smoke coverage.

### Second Release: Model-Aware Design

- Add categorical feature construction.
- Support `--model main-effects` and `--model main-plus-pairwise`.
- Report nominal feature count and estimable rank over the feasible space.
- Add regularized greedy D-optimal selection.
- Add optional exchange improvement.
- Compare D-efficiency against random samples in tests.

### Third Release: Evaluation Loop

- Add EDSL workflows over complete sampled configurations.
- Keep dimension-level ranking as a separate workflow.
- Store assessment results separately from consistency judgments.
- Optionally fit additive-plus-pairwise utility models.
- Add uncertainty-driven follow-up batches.

## Design Notes

- `config` is the feasible universe.
- `sample` is a reproducible assessment plan drawn from that universe.
- D-optimality belongs at the assessment-planning boundary, not in the core
  scoring loop.
- Coverage should precede D-optimality because it provides an intuitive
  morphological guarantee: the sample exercises major value combinations.
