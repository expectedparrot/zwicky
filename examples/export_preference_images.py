"""Export FileStore image answers from an EDSL preference-image Results package."""

from __future__ import annotations

import argparse
from pathlib import Path

from edsl import Results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--results", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()

    results = Results.git.load(Path(args.results).expanduser().resolve())
    config_ids = results.select("scenario.config_id").to_list()
    images = results.select("answer.configuration_image").to_list()
    output_dir = Path(args.output_dir).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    for config_id, image in zip(config_ids, images):
        suffix = image.suffix or "png"
        image.write(str(output_dir / f"{config_id}.{suffix}"))
    print(output_dir)


if __name__ == "__main__":
    main()
