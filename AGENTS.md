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
- generating feasible configurations
- creating assessment samples
- building EDSL `.ep` artifacts
- ingesting and analyzing EDSL utility results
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

Zwicky intentionally has no `edsl run`, `edsl report`, `utility run`, or
`utility report` command. The calling agent owns execution, waiting, retries,
credentials, and any UI-specific workflow.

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
main narrative.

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
