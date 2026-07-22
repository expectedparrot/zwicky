from __future__ import annotations

from typing import Any


METHOD_BRIEF = {
    "name": "General Morphological Analysis",
    "purpose": (
        "Explore a design or strategy space by decomposing a complex, mostly "
        "non-quantified problem into dimensions, enumerating values for each "
        "dimension, and pruning internally inconsistent combinations."
    ),
    "principles": [
        "Separate construction from evaluation: first define the possibility space, prune for consistency, sample feasible configurations when useful, then collect utility evidence from stakeholders or digital twins.",
        "Dimensions should be decision axes, not fixed assumptions. A creative result often comes from making a hidden assumption explicit as a dimension.",
        "Values within a dimension are alternatives and are never combined with each other.",
        "Cross-consistency assessment asks whether two values can coexist in one coherent solution, not whether the pair is attractive or high priority.",
        "Use `incompatible` only for hard contradictions. Use `tension` for combinations that are possible but require care.",
        "Use a multi-part rule when a combination is incompatible only when three or more particular values occur together; do not replace a conditional rule with overly broad pair exclusions.",
        "Record reasons for CCA judgments so later users can audit or revise the box.",
    ],
    "references": [
        {
            "title": "Fritz Zwicky, Discovery, Invention, Research through the Morphological Approach",
            "note": "Foundational book-length treatment of the morphological approach.",
        },
        {
            "title": "Tom Ritchey, General Morphological Analysis",
            "url": "https://www.swemorph.com/pdf/gma.pdf",
            "note": "Practical introduction to GMA and cross-consistency assessment.",
        },
        {
            "title": "Tom Ritchey, Problem Structuring Using Computer-Aided Morphological Analysis",
            "url": "https://doi.org/10.1057/palgrave.jors.2602177",
            "note": "Journal article on computer-aided morphological analysis for complex problem structuring.",
        },
        {
            "title": "Applications of General Morphological Analysis",
            "url": "https://www.amg.swemorph.com",
            "note": "Examples of GMA use across engineering design, policy analysis, and strategy.",
        },
    ],
}


REPORT_WRITING_GUIDANCE = {
    "audience": "Write for a decision-maker who needs the approach, tradeoffs, and recommendation without tool-internal terminology.",
    "rules": [
        "Describe the work as structured design-space exploration or morphological analysis; do not use the internal tool name in client-facing reports.",
        "Start with the decision context and the recommended path, then show the structured approach that produced it.",
        "Separate facts, assumptions, compatibility judgments, and recommendations.",
        "Name promoted configurations as concepts, not as raw IDs; include IDs only in an appendix or audit trail.",
        "Preserve reasons for eliminated combinations so readers can challenge or revise assumptions.",
        "Call out tensions as design risks with mitigations, not as failures.",
        "When stakeholder ranking evidence exists, summarize it as perspective evidence: report the overall ranking by dimension, where stakeholders agree or disagree, and the reasons behind the rankings.",
        "When an assessment sample exists, describe it as a reproducible plan for downstream evaluation, not as a score or recommendation.",
        "When utility results exist, summarize them as configuration-level evaluation evidence: top configurations, stakeholder disagreement, value-level patterns, and the reasons behind high or low scores.",
        "When model-aware sampling exists, name the feature model and acquisition policy and report its tradeoffs: coverage, rows per feature, prior influence, fit error, uncertainty, exploration setting, diversity setting, and estimated exploitation cost.",
        "Report sample coverage diagnostics in plain language: how many feasible configurations were candidates, how many were selected, and what value or pair coverage the sample achieved.",
        "Describe simulated stakeholders or digital-twin agents by how they were defined: single persona, customer population, internal team, or imported EDSL AgentList.",
        "Report which evaluator panel supplied each criterion; do not describe consumer preferences and expert operational judgments as interchangeable ratings from one population.",
        "When pairwise preference evidence exists, report response counts including indifference and Neither, whether the outside alternative was fitted, the price coefficient, within-dimension contrasts, model diagnostics, and the top predicted configurations.",
        "For respondent-specific preference models, identify the result as an elicited individual profile and distinguish observed choices from model predictions over unshown configurations.",
        "Use stakeholder rankings and utility scores to inform recommendations, but do not let aggregate scores override compatibility constraints, strategic judgment, or validation needs.",
        "End with validation steps, evidence needed, and unresolved choices.",
    ],
    "suggested_sections": [
        "Decision question",
        "Approach",
        "Key dimensions considered",
        "Eliminations and tensions",
        "Stakeholder perspectives",
        "Ranking evidence",
        "Assessment sample",
        "Configuration utility evidence",
        "Pairwise preference evidence",
        "Recommended configurations",
        "Validation plan",
        "Open questions",
    ],
    "stakeholder_ranking_sections": [
        {
            "title": "Stakeholder model setup",
            "purpose": "Explain which stakeholders or stakeholder groups were modeled, why they matter, and what descriptions were used to define their perspective.",
        },
        {
            "title": "Dimension-level preferences",
            "purpose": "Show the overall ranking for each dimension using `A > B > C` notation and note the aggregate scoring rule if used.",
        },
        {
            "title": "Areas of agreement and disagreement",
            "purpose": "Highlight where stakeholders converge, where they conflict, and what those conflicts imply for product or feature design.",
        },
        {
            "title": "Reasons behind rankings",
            "purpose": "Quote or summarize the substantive rationale for the rankings; reasons are usually more important than the order alone.",
        },
        {
            "title": "Implications for recommendation",
            "purpose": "Explain how rankings changed or supported the recommended concepts, and where judgment overrode rank order.",
        },
        {
            "title": "Validation caveats",
            "purpose": "State that simulated stakeholder rankings are hypotheses to validate with real users, internal experts, or market evidence.",
        },
    ],
}


INTERACTION_GUIDANCE = {
    "default_mode": "Iterative approval",
    "yolo_mode": (
        "If the user explicitly says yolo mode, make reasonable assumptions, record them, "
        "and continue without pausing for approval after each proposal."
    ),
    "rules": [
        "Before adding dimensions, present the proposed dimensions and ask for approval or edits.",
        "Before marking incompatibilities, present proposed eliminations with short reasons and ask for approval.",
        "Ask at most three clarifying questions at a time.",
        "Prefer yes/no or multiple-choice questions; include a recommended option when appropriate.",
        "When proceeding without an answer, state the assumption being made.",
        "For multi-question preference elicitation, publish the generated Humanize survey, give the respondent URL to the user, end the turn while they answer, and resume by downloading the EDSL Results after the user says they are finished.",
    ],
}


CLI_REFERENCE = {
    "working_directory": (
        "Use `zwicky -C <project-dir> ...` to run project commands from any shell cwd. "
        "The project directory is the visible directory created by `zwicky init`, not `.zwicky`."
    ),
    "golden_path": [
        'zwicky init <project-name> --problem "<decision question>"',
        'zwicky -C <project-dir> guide',
        'zwicky -C <project-dir> dim add <dimension-id-or-name> --values "value one,value two,value three"',
        'zwicky -C <project-dir> value add <dimension-id-or-name> "<additional value>"',
        'zwicky -C <project-dir> cca gaps',
        'zwicky -C <project-dir> cca set <value-a> <value-b> --verdict incompatible|tension|ok --reason "<why>"',
        "zwicky -C <project-dir> cca plot --output cca.svg --mode assessment",
        'zwicky -C <project-dir> rule add --values "value-a,value-b,value-c" --reason "<why the complete combination fails>"',
        "zwicky -C <project-dir> config generate --max-configs <n-at-most-100000>",
        "zwicky -C <project-dir> config stats",
        'zwicky -C <project-dir> config infer --select "value-a,value-b"',
        "zwicky -C <project-dir> diagnose",
        "zwicky -C <project-dir> sample create --method coverage --size <n> --seed <seed>",
        "zwicky -C <project-dir> sample export <sample-id> --path assessment.json",
        'zwicky -C <project-dir> stakeholders add --name "<name>" --description "<perspective>"',
        'zwicky -C <project-dir> criteria add "<name>" --question "<rating question>" --direction maximize|minimize [--evaluators stakeholder-a,stakeholder-b]',
        "zwicky -C <project-dir> utility build --sample <sample-id> [--instruction <text>] [--rationale-question <text>] [--low-label <text>] [--high-label <text>]",
        "edsl run <jobs.ep> --output <results.ep>",
        "zwicky -C <project-dir> utility ingest <utility-id> --results <results.ep>",
        "zwicky -C <project-dir> utility analyze <utility-id>",
        "zwicky -C <project-dir> utility preview <utility-id>",
        "zwicky -C <project-dir> utility compare <utility-id> --configs <id-a> <id-b>",
        "zwicky -C <project-dir> utility disagreement <utility-id>",
        "zwicky -C <project-dir> utility sensitivity <utility-id> --criteria a,b,c",
        "zwicky -C <project-dir> utility shortlist <utility-id> --criteria a,b,c --size 6",
        "zwicky -C <project-dir> model fit --assessment <utility-id> --criterion <criterion> --features main-effects|main-plus-pairwise",
        "zwicky -C <project-dir> sample create --method bayesian --surrogate <model-id> --acquisition thompson|ucb|uncertainty --size <n>",
        "zwicky -C <project-dir> utility plot <utility-id> --type pareto --x <criterion> --y <criterion> --output pareto.svg",
        "zwicky -C <project-dir> utility portfolio <utility-id> --criteria <a,b,...> --size <n>",
        "zwicky -C <project-dir> preference design --sample <sample-id> --pairs 40 --price-levels 6,8,10 --evaluators <stakeholder-id>",
        "zwicky -C <project-dir> preference build <preference-design-id>",
        "zwicky -C <project-dir> images ingest --results <image-results.ep> --name \"Option renders\"",
        "zwicky -C <project-dir> images list",
        "zwicky -C <project-dir> presentations ingest --results <writeup-results.ep> --name \"Concept writeups\"",
        "zwicky -C <project-dir> presentations list",
        "zwicky -C <project-dir> preference ingest <preference-id> --results <results.ep>",
        "zwicky -C <project-dir> preference fit <preference-id>",
        "zwicky -C <project-dir> config list",
        "zwicky -C <project-dir> config promote <cfg_id>",
        "zwicky -C <project-dir> report guide",
        "zwicky -C <project-dir> report template",
    ],
    "avoid": [
        "Do not use `zwicky add-dim`; the supported command is `zwicky dim add`.",
        "Do not rely on shell `cd ... && zwicky ...` in parallel tool calls; prefer `zwicky -C <project-dir> ...`.",
        "Do not pass the project name as a positional argument to subcommands after `init`; use `-C <project-dir>` instead.",
        "Do not edit files under `.zwicky/` directly; use CLI commands so the audit trail stays coherent.",
        "Do not present raw configuration IDs as concept names in a client-facing report.",
    ],
}


PHASE_GUIDES: dict[str, dict[str, Any]] = {
    "define_problem": {
        "goal": "State the design challenge broadly enough to invite alternatives but narrowly enough that every dimension is relevant.",
        "agent_instructions": [
            "Write the problem as a product, feature, service, or strategy design question.",
            "Avoid embedding a preferred solution in the problem statement.",
            "Name the project with a short noun phrase that can become a directory name.",
            "Ask clarifying questions before initialization unless the user has explicitly authorized yolo mode.",
        ],
        "clarifying_questions": [
            {
                "type": "multiple_choice",
                "question": "What kind of output should this analysis support?",
                "options": ["product strategy", "service design", "feature design", "market/package design"],
                "recommended": "product strategy",
            },
            {
                "type": "yes_no",
                "question": "Are there any non-negotiable constraints that should be fixed rather than explored as dimensions?",
            },
        ],
        "quality_checks": [
            "Could several very different concepts satisfy this problem?",
            "Is the intended user, context, or outcome clear enough to guide dimension choices?",
            "Have fixed requirements been separated from choices that belong in the box?",
        ],
        "example_commands": ['zwicky init smart-bottle --problem "Design a smart hydration product for office workers"'],
    },
    "identify_dimensions": {
        "goal": "Create the main independent axes of variation in the solution space.",
        "agent_instructions": [
            "Propose 4 to 8 dimensions for a useful first pass.",
            "Present the proposed dimension list to the user before adding it, unless yolo mode is active.",
            "Prefer dimensions that change the nature of the product or feature, such as user segment, interaction mode, delivery channel, pricing model, data source, workflow stage, or trust mechanism.",
            "Do not use dimensions for evaluation criteria such as feasibility, revenue, or delight; those belong after configuration generation.",
            "Keep dimensions roughly orthogonal. If two dimensions always move together, merge or reframe them.",
        ],
        "proposal_prompt": {
            "message": "I propose these dimensions for the design space. Should I add them?",
            "response_options": ["yes", "edit first", "yolo mode: proceed with reasonable guesses"],
        },
        "clarifying_questions": [
            {
                "type": "multiple_choice",
                "question": "How broad should the first pass be?",
                "options": ["focused: 4-5 dimensions", "balanced: 6-8 dimensions", "wide: 9+ dimensions"],
                "recommended": "balanced: 6-8 dimensions",
            },
            {
                "type": "yes_no",
                "question": "Should buyer/user segment be a dimension in this analysis?",
            },
        ],
        "quality_checks": [
            "Does each dimension have at least two plausible values?",
            "Would changing one dimension produce meaningfully different concepts?",
            "Are hidden assumptions represented as dimensions rather than silently fixed?",
        ],
        "example_commands": [
            'zwicky dim add user --values "new users,power users,admins"',
            'zwicky dim add interaction --values "guided wizard,chat,checklist"',
        ],
    },
    "assign_values": {
        "goal": "Populate each dimension with concrete, mutually exclusive alternatives.",
        "agent_instructions": [
            "Use short, specific value names that can be understood inside a configuration.",
            "Aim for 3 to 7 values per dimension in early work; add more only when the box remains manageable.",
            "Include at least one conventional value and one non-obvious value for creative range.",
            "Split a value into a new dimension if it contains multiple independent choices.",
            "Show proposed values for each dimension and ask for approval before adding many values, unless yolo mode is active.",
        ],
        "proposal_prompt": {
            "message": "I propose these values for each dimension. Should I add them?",
            "response_options": ["yes", "edit first", "yolo mode: proceed with reasonable guesses"],
        },
        "clarifying_questions": [
            {
                "type": "multiple_choice",
                "question": "How many values should each dimension usually have?",
                "options": ["lean: 2-3", "standard: 3-5", "exploratory: 5-7"],
                "recommended": "standard: 3-5",
            }
        ],
        "quality_checks": [
            "Can exactly one value from this dimension be chosen in a configuration?",
            "Are values at the same level of abstraction?",
            "Would a domain expert understand the value without a long explanation?",
        ],
        "example_commands": ['zwicky value add interaction "ambient prompt"'],
    },
    "cross_consistency_assessment": {
        "goal": "Judge every cross-dimension value pair for internal compatibility.",
        "agent_instructions": [
            "Use the CCA gaps command to find unjudged pairs.",
            "For each pair, ask: can these two choices coexist in a coherent product or feature concept?",
            "Batch proposed eliminations and tensions for user review before recording them, unless yolo mode is active.",
            "Mark `incompatible` only when the pair creates a contradiction, violates a hard requirement, or makes implementation incoherent.",
            "Mark `tension` when the pair could work but needs mitigation, explanation, sequencing, or extra design effort.",
            "Mark `ok` when the pair is compatible enough to preserve.",
            "Always include a concise reason; it is part of the audit trail.",
        ],
        "proposal_prompt": {
            "message": "I propose these incompatibilities and tensions. Should I record them?",
            "response_options": ["yes", "show fewer at a time", "edit reasons", "yolo mode: proceed with reasonable guesses"],
        },
        "clarifying_questions": [
            {
                "type": "multiple_choice",
                "question": "How strict should eliminations be?",
                "options": ["strict: prune contradictions only", "moderate: prune incoherent go-to-market combinations", "loose: mark most concerns as tensions"],
                "recommended": "strict: prune contradictions only",
            },
            {
                "type": "yes_no",
                "question": "Should implementation difficulty be treated as a tension rather than an incompatibility?",
            },
        ],
        "quality_checks": [
            "Are judgments about compatibility rather than preference?",
            "Are hard constraints distinguished from soft tensions?",
            "Are reasons specific enough to revise later?",
        ],
        "example_commands": [
            'zwicky cca set interaction.chat user.admins --verdict ok --reason "Admins can use conversational setup for complex workflows"',
            'zwicky cca set channel.email interaction.gesture --verdict incompatible --reason "Gesture interaction requires an active app surface"',
        ],
    },
    "generate_configurations": {
        "goal": "Generate the surviving configurations after removing combinations containing incompatible pairs.",
        "agent_instructions": [
            "Run generation only after the important CCA gaps have been judged.",
            "Inspect stats to understand how much of the original design space survived.",
            "If the full feasible universe is large, create a reproducible assessment sample instead of asking a downstream evaluator to inspect every configuration.",
            "Use `sample create --method coverage` when the goal is to exercise many cross-dimension value pairs in a small assessment plan.",
            "Review tensions in surviving configurations before promotion.",
            "Summarize proposed eliminations before generation if there are new incompatibilities the user has not reviewed.",
        ],
        "quality_checks": [
            "Were all required hard constraints encoded as `incompatible` CCA judgments?",
            "Is the surviving count small enough to inspect?",
            "If not, is there a sample plan with value and pair coverage diagnostics?",
            "Do generated configurations include surprising but coherent combinations?",
        ],
        "example_commands": [
            "zwicky config generate",
            "zwicky config stats",
            "zwicky sample create --method coverage --size 30 --seed 123",
            "zwicky sample export <sample-id> --path assessment.json",
        ],
    },
    "select_promising": {
        "goal": "Promote coherent configurations that deserve downstream evaluation, prototyping, testing, or scoring.",
        "agent_instructions": [
            "Now evaluate attractiveness, novelty, strategic fit, cost, or user value.",
            "If stakeholders and an assessment sample exist, consider running `zwicky utility build --sample <sample-id>` before final promotion.",
            "Use utility results to identify configurations with strong stakeholder support and the reasons behind that support.",
            "Promote several contrasting configurations rather than only the obvious winner.",
            "Do not delete coherent configurations just because they are not currently favored.",
            "Present candidate configurations with short concept names and ask the user which to promote, unless yolo mode is active.",
        ],
        "proposal_prompt": {
            "message": "I propose these configurations for downstream evaluation. Which should I promote?",
            "response_options": ["promote recommended set", "promote fewer", "promote different set", "yolo mode: choose for me"],
        },
        "clarifying_questions": [
            {
                "type": "multiple_choice",
                "question": "What should promotion optimize for?",
                "options": ["strategic fit", "speed to test", "novelty", "commercial potential"],
                "recommended": "strategic fit",
            }
        ],
        "quality_checks": [
            "Are promoted configurations internally consistent?",
            "Do selected configurations cover meaningfully different product directions?",
            "Have tensions been considered as design risks rather than ignored?",
        ],
        "example_commands": [
        "zwicky utility build --sample <sample-id>",
        "zwicky utility build --all-configs --rationale none --batch-size <n>",
        "edsl run <jobs.ep> --output <results.ep>",
        "zwicky utility ingest <utility-id> --results <results.ep> [<more-results.ep> ...]",
            "zwicky report template",
            "zwicky config list",
            "zwicky config promote <cfg_id>",
            "zwicky config list --promising",
        ],
    },
    "create_sample": {
        "goal": "Create a reproducible assessment plan when the feasible configuration universe is too large to inspect directly.",
        "agent_instructions": [
            "Use samples to choose internally consistent configurations for downstream assessment; do not treat samples as scores or recommendations.",
            "If exhaustive digital-twin scoring is affordable, prefer `--all-configs` rather than sampling.",
            "Do not materialize a large universe merely to count or sample it; `config generate` has a hard 100,000-record cap and implicit sampling does not require generation.",
            "For implicit pools, report theoretical Cartesian count, candidate-pool size, attempts, acceptance rate, exclusions, and whether the space was exhausted.",
            "Prefer `coverage` when intuitive value-pair representation matters most; prefer `d-optimal` when the sample will support a main-effects or pairwise surrogate model.",
            "After scored evidence exists, use Bayesian sampling with a fitted surrogate for adaptive follow-up batches and automatically exclude already observed configurations.",
            "Explicitly report information-versus-coverage, model-complexity-versus-sample-size, exploration-versus-exploitation, and quality-versus-diversity tradeoffs from the artifact.",
            "Use a deterministic seed and report it so the sample can be reproduced.",
            "Export the sample when another person, model, survey, or experiment will evaluate the configurations.",
            "After sampling, summarize candidate count, actual sample size, value coverage, and pair coverage before asking what should be assessed next.",
        ],
        "proposal_prompt": {
            "message": "The feasible universe is large. Should I create a coverage sample for downstream assessment?",
            "response_options": ["create coverage sample", "inspect full config list", "promote concepts directly", "yolo mode: sample then proceed"],
        },
        "clarifying_questions": [
            {
                "type": "multiple_choice",
                "question": "How many configurations should the first assessment plan include?",
                "options": ["small: 12", "standard: 30", "broad: 50"],
                "recommended": "standard: 30",
            }
        ],
        "quality_checks": [
            "Does the sample include only feasible configurations?",
            "Are sample method, size, and seed recorded?",
            "Are value coverage and pair coverage reported?",
            "For model-aware samples, are feature count, rows per feature, prior influence, and acquisition parameters reported?",
            "Has the user been told what predicted-score concession was made for exploration or batch diversity?",
            "Is it clear who or what will evaluate the sampled configurations next?",
        ],
        "example_commands": [
            "zwicky sample create --method coverage --size 30 --seed 123",
            "zwicky sample create --method d-optimal --features main-plus-pairwise --candidate-pool 10000 --size 100 --seed 123",
            "zwicky sample create --method bayesian --surrogate <model-id> --acquisition ucb --candidate-pool 10000 --exploration 1.5 --diversity 0.25 --size 50",
            "zwicky sample stats <sample-id>",
            "zwicky sample export <sample-id> --path assessment.json",
        ],
    },
    "evaluate_utility": {
        "goal": "Use registered stakeholders or digital twins to rate complete feasible configurations and explain their utility judgments.",
        "agent_instructions": [
            "Use `--all-configs` whenever exhaustive digital-twin scoring is affordable; otherwise use coverage or D-optimal initialization followed by adaptive Bayesian batches.",
            "Make sure stakeholder descriptions or imported AgentLists contain enough context to judge their assigned criteria.",
            "Route consumer preferences to consumer personas and specialist criteria such as cost, feasibility, or operations to qualified expert evaluators.",
            "Review the exact criterion questions before building. Use `--instruction`, `--rationale-question`, `--low-label`, and `--high-label` when the default interview framing does not match the study.",
            "After `utility build`, read the returned `run_command` and run the EDSL `jobs.ep` package directly from the driving agent's environment.",
            "Save EDSL results to the returned `results.ep` path, then ingest them with `zwicky utility ingest <utility-id> --results <results.ep>`.",
            "Zwicky should not run the EDSL job; the calling agent owns credentials, remote inference mode, waiting, retries, and UI-specific workflows.",
            "After results are ingested, analyze them before promoting final concepts.",
            "When continuing adaptively, fit a criterion-specific model from all accumulated assessment IDs, inspect its diagnostics, then create the next Bayesian sample.",
            "Summarize both scores and rationales; the reasons explain value interactions that dimension-level rankings cannot see.",
        ],
        "proposal_prompt": {
            "message": "A sample and stakeholders exist. Should I build a configuration utility assessment?",
            "response_options": ["build utility assessment", "edit stakeholders first", "skip to promotion", "yolo mode: build then proceed"],
        },
        "clarifying_questions": [
            {
                "type": "multiple_choice",
                "question": "What utility scale should the assessment use?",
                "options": ["5-point", "7-point", "10-point"],
                "recommended": "7-point",
            }
        ],
        "quality_checks": [
            "Does the assessment use complete configurations rather than isolated levels?",
            "Are all assessed configurations feasible under CCA constraints?",
            "Does each criterion have an evaluator panel qualified to judge it?",
            "Do stakeholder descriptions provide enough context for their assigned ratings?",
            "Do the criterion question, agent instruction, rationale prompt, and scale anchors express the intended evaluation task?",
            "Will the report include rationales and disagreement, not just averages?",
        ],
        "example_commands": [
            "zwicky utility build --sample <sample-id> --scale 7",
            "zwicky utility build --sample <sample-id> --instruction <text> --rationale-question <text> --low-label <text> --high-label <text>",
            "edsl run <jobs.ep> --output <results.ep>",
            "zwicky utility ingest <utility-id> --results <results.ep>",
            "zwicky utility analyze <utility-id>",
            "zwicky report template",
        ],
    },
    "review_utility": {
        "goal": "Convert analyzed utility results into structured evidence artifacts for the separate report-writing agent.",
        "agent_instructions": [
            "Run `zwicky guide` and follow the first command in `decision_handoff.next_artifact_commands`.",
            "Preview the exact study design before execution and retain `preview.json` as prompt provenance.",
            "Compare the leading configurations side by side using readable values, criterion means, stakeholder scores, rationales, and Pareto status.",
            "Generate disagreement and weight-sensitivity artifacts before treating a mean-score leader as stable.",
            "Create an explained shortlist from the selected-criteria Pareto frontier; do not ask Zwicky to write the final narrative report.",
            "When the handoff is ready, call `zwicky report guide` and write the report from the listed evidence paths.",
        ],
        "proposal_prompt": {
            "message": "Utility results are available. Should I build the structured decision handoff?",
            "response_options": ["build next artifact", "inspect analysis first", "return to evaluation"],
        },
        "clarifying_questions": [],
        "quality_checks": [
            "Does the comparison use the actual finalists under discussion?",
            "Does disagreement distinguish stakeholder segments rather than reporting only an overall mean?",
            "Does sensitivity use the criteria that matter for the decision?",
            "Does every shortlist entry state why it was included and its principal tradeoff?",
        ],
        "example_commands": [
            "zwicky utility preview <utility-id>",
            "zwicky utility compare <utility-id> --configs <id-a> <id-b> <id-c>",
            "zwicky utility disagreement <utility-id>",
            "zwicky utility sensitivity <utility-id> --criteria a,b,c --draws 1000 --seed 123",
            "zwicky utility shortlist <utility-id> --criteria a,b,c --size 6",
            "zwicky report guide",
        ],
    },
    "complete": {
        "goal": "Compile a client-facing report and use the promoted configurations as inputs to downstream design, research, scoring, or simulation.",
        "agent_instructions": [
            "Summarize each promoted configuration as a product or feature concept.",
            "Carry forward CCA reasons and tensions as assumptions and risks.",
            "If stakeholder ranking results exist, include them as a stakeholder perspectives section before final recommendations.",
            "If utility results exist, include them as configuration-level evidence: top-rated configurations, stakeholder-specific differences, value-level patterns, and rationale themes.",
            "Use `zwicky report guide` and `zwicky report template` for structure, then write the final report in the calling agent's study writeup directory.",
            "Describe stakeholder agents or twins by the evidence and assumptions used to construct them.",
            "If new information changes compatibility, update CCA judgments and regenerate.",
            "Write the narrative report as `writeup/report.md` in the EP agent study structure; Zwicky should not generate the report file.",
            "Write client-facing prose using the shared report-writing guidance.",
        ],
        "quality_checks": [
            "Can each promoted configuration be explained as a coherent concept?",
            "Are unresolved tensions visible to the next workflow?",
            "Is evaluation clearly separated from the morphology-building record?",
            "Does the report distinguish compatibility pruning, stakeholder preference ranking, and final recommendation logic?",
            "Are stakeholder rankings explained with reasons rather than presented as unexplained scores?",
            "Are configuration utility scores explained with reasons rather than presented as unexplained numbers?",
        ],
        "example_commands": [
            "zwicky report guide",
            "zwicky report template",
        ],
    },
}


def guide_for_phase(phase: str) -> dict[str, Any]:
    return PHASE_GUIDES[phase]


def method_brief() -> dict[str, Any]:
    return METHOD_BRIEF


def report_writing_guidance() -> dict[str, Any]:
    return REPORT_WRITING_GUIDANCE


def interaction_guidance() -> dict[str, Any]:
    return INTERACTION_GUIDANCE


def cli_reference() -> dict[str, Any]:
    return CLI_REFERENCE
