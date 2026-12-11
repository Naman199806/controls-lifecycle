"""Brief 165: the improvement-plan script on synthetic brick-plant files (reader, output shape, CLI, determinism).

The full story (plan, score, traps, next moves, AI display) is in tests/e2e/test_improvement_plan.py."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import improvement_fixtures as fx  # noqa: E402

from scripts.public_proof import improvement as im  # noqa: E402

HC_160 = Path(__file__).resolve().parent / "fixtures" / "heavy_clay"


def test_reader_keeps_line_numbers_and_planned_types_and_skips_blank_rows(tmp_path):
    folder = fx.write(tmp_path / "hc")
    before = im.read_log(folder / im.BEFORE)
    after = im.read_log(folder / im.AFTER)
    assert len(before) == len(fx.before_rows()) and len(after) == len(fx.after_rows())
    assert before[0].ref == "DowntimeDataset.csv line 2" and before[0].note == fx.BRICKS
    assert after[5].ref == "DowntimeDataset_afterLSS.csv line 8"          # after the blank row at line 7
    assert [s.planned for s in before].count(True) == 1
    assert after[3].stop == "WIRE FAILURE" and after[3].minutes == 6.0


def test_build_writes_every_section(tmp_path):
    out = im.build(fx.write(tmp_path / "hc"))
    assert set(out) == {"method_version", "dataset", "rules", "engines", "plan", "score", "summary", "traps",
                        "next_moves", "credit"}
    assert out["dataset"]["before"]["working_days"] == 20 and out["dataset"]["after"]["working_days"] == 10
    assert out["engines"]["pm_audit"]["ran"] is False and "PM" in out["engines"]["pm_audit"]["why"]
    assert out["plan"][0]["label_english"] == "broken bricks"
    assert out["plan"][1]["label_english"] == "slipping transfer car exit line 5 6"
    assert "Racklore played no part" in out["credit"]
    assert len(out["next_moves"]["items"]) <= im.NEXT_MOVES


def test_cli_check_runs_twice_and_writes_the_same_file(tmp_path):
    folder = fx.write(tmp_path / "hc")
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    assert im.main(["--data", str(folder), "--out", str(a), "--check"]) == 0
    assert im.main(["--data", str(folder), "--out", str(b)]) == 0
    assert a.read_bytes() == b.read_bytes()
    json.loads(a.read_text(encoding="utf-8"))


def test_cli_says_what_to_do_when_the_data_is_missing(tmp_path, capsys):
    assert im.main(["--data", str(tmp_path / "nothing"), "--out", str(tmp_path / "x.json")]) == 2
    assert "scripts.public_proof.fetch" in capsys.readouterr().err


def test_runs_on_brief_160s_fixtures_too():
    """Their notes are mostly '-': every problem is named by its stop name, nothing breaks."""
    out = im.build(HC_160)
    assert out["plan"] and all(p["basis"] in ("stop_name", "note", "mixed") for p in out["plan"])
    assert im.dumps(out) == im.dumps(im.build(HC_160))
