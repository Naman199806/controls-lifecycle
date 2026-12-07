import json
import shutil
from pathlib import Path

import pytest

from ai.evals import (EvalReport, estimate_cost, load_golden, load_prices, run_eval)
from ai.evals.__main__ import main
from ai.evals.cost import Price
from ai.evals.harness import percentile
from ai.evals.scorers import SCORERS, numeric_tolerance
from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage

FIXTURES = Path(__file__).parent / "fixtures"


def write_jsonl(path, rows):
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return path


# --- cost ---------------------------------------------------------------

def test_cost_known_model():
    c = estimate_cost(Usage(1_000_000, 1_000_000), "claude-sonnet-5-5", prices=load_prices())
    assert c == pytest.approx(3 + 15)


def test_cost_dated_snapshot_uses_alias_price():
    a = estimate_cost(Usage(1000, 500), "claude-haiku-5-5")
    b = estimate_cost(Usage(1000, 500), "claude-haiku-5-5-20261001")
    assert a is not None and a == b


def test_cost_unknown_model_is_none():
    assert estimate_cost(Usage(10, 10), "mystery-model") is None


def test_price_table_override(tmp_path, monkeypatch):
    p = tmp_path / "prices.json"
    p.write_text(json.dumps({"my-model": {"input": 2, "output": 4}}), encoding="utf-8")
    monkeypatch.setenv("AI_PRICE_TABLE", str(p))
    prices = load_prices()
    assert prices["my-model"] == Price(2, 4)
    assert "claude-opus-5-5" in prices
    assert estimate_cost(Usage(500_000, 250_000), "my-model", prices) == pytest.approx(2.0)


# --- scorers --------------------------------------------------------------

def test_exact_scorer_per_field():
    s = SCORERS["exact"]
    assert s({"a": 1, "b": 2, "c": 9}, {"a": 1, "b": 3}) == {"a": True, "b": False}
    assert s("x", "x") == {"value": True}


def test_exact_scorer_missing_field_is_false():
    assert SCORERS["exact"]({}, {"a": 1}) == {"a": False}


def test_normalized_catalog_scorer():
    s = SCORERS["normalized_catalog"]
    r = s({"catalog_number": " 1756-ib16/a ", "manufacturer": "Siemens"},
          {"catalog_number": "1756-IB16/A", "manufacturer": "Siemens"})
    assert r == {"catalog_number": True, "manufacturer": True}
    assert s({"catalog_number": "1756-IB32"}, {"catalog_number": "1756-IB16"}) == {"catalog_number": False}


def test_numeric_tolerance_scorer():
    s = numeric_tolerance(rel=0.05)
    assert s({"v": "24.5"}, {"v": 24}) == {"v": True}
    assert s({"v": 30}, {"v": 24}) == {"v": False}
    assert s({"v": True}, {"v": 1}) == {"v": False}
    assert s({"v": "n/a"}, {"v": "n/a"}) == {"v": True}


# --- golden loading -------------------------------------------------------

def test_load_golden_explicit_and_legacy(tmp_path):
    p = tmp_path / "g.jsonl"
    p.write_text(
        json.dumps({"id": "a", "input": {"q": 1}, "expected": {"x": 1}}) + "\n\n"
        + json.dumps({"image": "img.png", "expected": {"x": 2}}) + "\n",
        encoding="utf-8")
    rows = load_golden(p)
    assert [r.id for r in rows] == ["a", "row-3"]
    assert rows[0].input == {"q": 1}
    assert rows[1].input == {"image": "img.png"}


def test_load_golden_requires_expected(tmp_path):
    p = write_jsonl(tmp_path / "g.jsonl", [{"input": 1}])
    with pytest.raises(ValueError):
        load_golden(p)


def test_repo_golden_set_loads():
    rows = load_golden(Path(__file__).parent.parent / "evals" / "nameplate_golden.jsonl")
    assert len(rows) >= 10 and all("image" in r.input for r in rows)


# --- harness ----------------------------------------------------------------

def test_percentile_nearest_rank():
    assert percentile([], 50) == 0.0
    assert percentile([1, 2, 3, 4], 50) == 2
    assert percentile(list(range(1, 101)), 95) == 95


class Clock:
    def __init__(self, steps):
        self.t, self.steps = 0.0, iter(steps)

    def __call__(self):
        self.t += next(self.steps)
        return self.t


def test_run_eval_metrics_and_report(tmp_path):
    golden = write_jsonl(tmp_path / "g.jsonl", [
        {"id": "1", "input": "a", "expected": {"k": "A", "n": "1"}},
        {"id": "2", "input": "b", "expected": {"k": "B", "n": "2"}},
        {"id": "3", "input": "boom", "expected": {"k": "C", "n": "3"}},
    ])
    answers = {"a": {"k": "A", "n": "1"}, "b": {"k": "B", "n": "9"}}

    def task(inp):
        if inp == "boom":
            raise RuntimeError("model fell over")
        return answers[inp], LLMResponse(usage=Usage(1000, 100), model="claude-sonnet-5-5")

    # each row: start then end -> latencies 1.0, 2.0, 3.0
    clock = Clock([0, 1.0, 0, 2.0, 0, 3.0])
    out = tmp_path / "report.md"
    rep = run_eval(task, golden, SCORERS["exact"], task_name="demo", clock=clock, report_path=out)

    assert isinstance(rep, EvalReport) and rep.n == 3
    assert rep.per_field_accuracy == {"k": pytest.approx(2 / 3), "n": pytest.approx(1 / 3)}
    assert rep.exact_match_rate == pytest.approx(1 / 3)
    assert rep.input_tokens == 2000 and rep.output_tokens == 200 and rep.total_tokens == 2200
    assert rep.cost_usd == pytest.approx(2 * (1000 * 3 + 100 * 15) / 1e6)
    assert rep.model == "claude-sonnet-5-5"
    assert [r.id for r in rep.errors] == ["3"] and "model fell over" in rep.errors[0].error
    assert rep.p50_latency_s == pytest.approx(2.0)
    assert rep.p95_latency_s == pytest.approx(3.0)
    md = out.read_text(encoding="utf-8")
    assert "demo" in md and "Exact-match rate: 33.3%" in md and "model fell over" in md


def test_run_eval_plain_prediction_and_unknown_cost(tmp_path):
    golden = write_jsonl(tmp_path / "g.jsonl", [{"input": 1, "expected": 1}])
    rep = run_eval(lambda x: x, golden, SCORERS["exact"])
    assert rep.exact_match_rate == 1.0 and rep.total_tokens == 0
    rep2 = run_eval(lambda x: (x, Usage(5, 5)), golden, SCORERS["exact"], model="mystery")
    assert rep2.cost_usd is None


# --- CLI through the nameplate task with FakeLLM ------------------------------

def test_cli_nameplate_with_fake_llm(tmp_path, capsys):
    shutil.copy(FIXTURES / "nameplate_ab_1756_ib16.png", tmp_path / "eval_plate.png")
    golden = write_jsonl(tmp_path / "eval_golden.jsonl", [
        {"id": "ib16", "image": "eval_plate.png",
         "expected": {"manufacturer": "Rockwell Automation", "catalog_number": "1756-IB16/A"}},
    ])
    reply = json.dumps({"manufacturer": "Rockwell Automation", "catalog_number": "1756-IB16/A",
                        "product_type": "plc_module", "overall_confidence": 0.9})
    llm = FakeLLM([LLMResponse(text=reply, usage=Usage(1200, 80), model="claude-haiku-5-5")])
    out = tmp_path / "out.md"
    assert main(["nameplate", str(golden), "--out", str(out)], llm=llm) == 0
    printed = capsys.readouterr().out
    assert "100.0%" in printed or "1.00" in printed
    assert out.is_file() and len(llm.calls) == 1
