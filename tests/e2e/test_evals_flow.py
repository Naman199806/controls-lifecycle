"""Eval runner, end to end, no network.

`scripts/run_evals.py --task all` replays every golden set through FakeLLM and writes one
Markdown + JSON report per task. If this breaks, a feature's contract drifted from its golden set.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _runner():
    spec = importlib.util.spec_from_file_location("run_evals_e2e", ROOT / "scripts" / "run_evals.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_scripted_eval_run_reports_every_task(tmp_path, capsys):
    assert _runner().main(["--task", "all", "--out-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert out.index("Estimated cost total") < out.index("nameplate: n=")

    sizes = {"nameplate": 30, "copilot": 25, "lifecycle": 15}
    for task, n in sizes.items():
        data = json.loads(next(tmp_path.glob(f"*-{task}-scripted.json")).read_text(encoding="utf-8"))
        assert data["n"] == n and data["exact_match"] == 1.0 and data["errors"] == []
        assert next(tmp_path.glob(f"*-{task}-scripted.md")).stat().st_size > 0
    copilot = json.loads(next(tmp_path.glob("*-copilot-scripted.json")).read_text(encoding="utf-8"))
    assert copilot["per_field_accuracy"]["no_safety_claim"] == 1.0
