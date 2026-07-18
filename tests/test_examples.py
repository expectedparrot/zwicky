from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]


def test_hot_dog_demo_exercises_complete_tradeoff_workflow(tmp_path: Path) -> None:
    subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "examples" / "run_demos.py"),
            "--example",
            "hot-dog",
            "--output",
            str(tmp_path),
        ],
        cwd=REPO_ROOT,
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
        check=True,
        capture_output=True,
        text=True,
    )

    writeup = tmp_path / "hot-dog" / "writeup"
    summary = json.loads((writeup / "demo-summary.json").read_text(encoding="utf-8"))
    portfolio = json.loads((writeup / "portfolio.json").read_text(encoding="utf-8"))
    assert summary["feasible_configurations"] == 72
    assert summary["digital_twins"] == 3
    assert len(summary["criteria"]) == 3
    assert len(summary["pareto_plots"]) == 2
    assert (writeup / "cca.svg").exists()
    assert (writeup / "adaptive-summary.json").exists()
    assert all(Path(path).exists() for path in summary["pareto_plots"])
    assert 1 <= portfolio["size"] <= 8
