"""Generate one canonical EDSL image per sampled morphological configuration."""

from __future__ import annotations

import argparse
from pathlib import Path

from edsl import QuestionImageGeneration, Scenario, ScenarioList

from zwicky.core import Store, find_sample, value_name_map


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    parser.add_argument("--sample", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--model", default="gemini-3.1-flash-image")
    parser.add_argument("--service", default="google")
    args = parser.parse_args()

    store = Store.open(Path(args.project).expanduser().resolve())
    sample = find_sample(store, args.sample)
    labels = value_name_map(store.dimensions())
    scenarios = ScenarioList(
        [
            Scenario(
                {
                    "config_id": config["id"],
                    "description": ", ".join(
                        labels.get(value, value) for value in config["values"]
                    ),
                }
            )
            for config in sample["configurations"]
        ]
    )
    question = QuestionImageGeneration(
        question_name="configuration_image",
        question_text=(
            "Create a realistic editorial food photograph of one complete hot dog "
            "concept with these attributes: {{ description }}. Show the entire hot dog "
            "and its serving presentation clearly. Use a neutral warm-gray studio "
            "background, soft natural light, a three-quarter camera angle, and consistent "
            "scale. Accurately depict the named bun, sausage, topping, and service style. "
            "No text, labels, prices, logos, packaging brands, hands, or people."
        ),
        model=args.model,
        service_name=args.service,
        aspect_ratio="4:3",
    )
    results = question.by(scenarios).run()
    output = Path(args.output).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    results.git.save(output, message="Generate canonical preference images")
    print(output)


if __name__ == "__main__":
    main()
