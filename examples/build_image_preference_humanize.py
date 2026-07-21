"""Build and optionally publish native FileStore pair comparisons in Humanize."""

from __future__ import annotations

import argparse
import json
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from edsl import Jobs, QuestionMultipleChoice, Results, Scenario, ScenarioList, Survey


IMAGE_COMPARISON_CSS = (Path(__file__).with_name("humanize_image_comparison.css")).read_text(
    encoding="utf-8"
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--results", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--name", default="Hot-dog image comparison prototype")
    args = parser.parse_args()

    results = Results.git.load(Path(args.results).expanduser().resolve())
    config_ids = results.select("scenario.config_id").to_list()
    descriptions = results.select("scenario.description").to_list()
    images = results.select("answer.configuration_image").to_list()

    pair_scenarios = []
    for left in range(0, len(images), 2):
        right = left + 1
        pair_scenarios.append(
            Scenario(
                {
                    "pair_id": f"image-pair-{left // 2 + 1:02d}",
                    "config_a": config_ids[left],
                    "description_a": descriptions[left],
                    "image_a": images[left],
                    "config_b": config_ids[right],
                    "description_b": descriptions[right],
                    "image_b": images[right],
                }
            )
        )
    scenarios = ScenarioList(pair_scenarios)
    question = QuestionMultipleChoice(
        question_name="image_preference",
        question_text="""## Which option would you choose?

{{ scenario.image_a }}

{{ scenario.description_a }}

{{ scenario.image_b }}

{{ scenario.description_b }}""",
        question_options=[
            "Option A",
            "Option B",
            "They seem about the same",
            "Neither",
        ],
    )
    survey = Survey([question], name="zwicky_native_image_preference")
    jobs = Jobs(survey=survey, scenarios=scenarios)

    output_dir = Path(args.output_dir).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    with redirect_stdout(StringIO()):
        survey.git.save(output_dir / "survey.ep", message="Create image preference survey")
        scenarios.git.save(output_dir / "scenario_list.ep", message="Create image pair scenarios")
        jobs.git.save(output_dir / "jobs.ep", message="Create native image preference jobs")

    output = {
        "output_dir": str(output_dir),
        "pairs": len(pair_scenarios),
        "survey": str(output_dir / "survey.ep"),
        "scenario_list": str(output_dir / "scenario_list.ep"),
        "jobs": str(output_dir / "jobs.ep"),
    }
    if args.publish:
        details = jobs.humanize(
            human_survey_name=args.name,
            scenario_list_method="loop",
            survey_visibility="private",
            scenario_list_visibility="private",
            humanize_schema={"survey": {"custom_css": IMAGE_COMPARISON_CSS}},
        )
        output["humanize"] = dict(details)
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
