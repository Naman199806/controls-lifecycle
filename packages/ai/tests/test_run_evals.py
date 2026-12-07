"""scripts/run_evals.py: cost gate, --limit, scripted runs and report files. Never touches the network."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]


def _load():
    spec = importlib.util.spec_from_file_location("run_evals", ROOT / "scripts" / "run_evals.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


run_evals = _load()


def _no_real_llm(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("a real provider was built")
    monkeypatch.setattr(run_evals, "get_llm", boom)


def test_real_provider_without_yes_spend_is_refused(monkeypatch, tmp_path, capsys):
    _no_real_llm(monkeypatch)
    monkeypatch.setenv("AI_MODEL", "claude-haiku-5-5")
    code = run_evals.main(["--task", "copilot", "--provider", "anthropic", "--limit", "2",
                           "--out-dir", str(tmp_path)])
    out = capsys.readouterr()
    assert code == 2
    assert "Estimated cost" in out.out
    assert "--yes-spend" in out.err
    assert not list(tmp_path.iterdir())


def test_estimate_prints_unknown_price_for_unpriced_model(monkeypatch, tmp_path, capsys):
    _no_real_llm(monkeypatch)
    monkeypatch.delenv("AI_PRICE_TABLE", raising=False)
    run_evals.main(["--task", "lifecycle", "--provider", "openai", "--model", "no-such-model",
                    "--out-dir", str(tmp_path)])
    assert "unknown price" in capsys.readouterr().out


def test_estimate_scales_with_rows_and_price():
    est = run_evals.estimate("copilot", 10, "claude-haiku-5-5")
    assert est is not None and est > 0
    assert run_evals.estimate("copilot", 20, "claude-haiku-5-5") == pytest.approx(2 * est)
    assert run_evals.estimate("copilot", 10, "no-such-model") is None


def test_real_provider_with_yes_spend_uses_get_llm(monkeypatch, tmp_path):
    from ai.core.fake import FakeLLM
    from ai.core.llm import LLMResponse, Usage

    built = []

    def fake_get_llm(provider):
        built.append(provider)
        return FakeLLM([LLMResponse(text="Not in the data.", usage=Usage(10, 5), model="claude-haiku-5-5")])

    monkeypatch.setattr(run_evals, "get_llm", fake_get_llm)
    monkeypatch.setenv("AI_MODEL", "claude-haiku-5-5")
    code = run_evals.main(["--task", "copilot", "--provider", "anthropic", "--limit", "1",
                           "--yes-spend", "--out-dir", str(tmp_path)])
    assert code == 0 and built == ["anthropic"]
    data = json.loads(next(tmp_path.glob("*-copilot-anthropic.json")).read_text(encoding="utf-8"))
    assert data["n"] == 1 and data["input_tokens"] == 10


@pytest.mark.parametrize("task", ["nameplate", "copilot", "lifecycle"])
def test_scripted_run_writes_markdown_and_json(task, tmp_path):
    code = run_evals.main(["--task", task, "--limit", "3", "--out-dir", str(tmp_path)])
    assert code == 0
    md = list(tmp_path.glob(f"*-{task}-scripted.md"))
    js = list(tmp_path.glob(f"*-{task}-scripted.json"))
    assert len(md) == 1 and len(js) == 1
    data = json.loads(js[0].read_text(encoding="utf-8"))
    assert data["n"] == 3
    assert data["exact_match"] == 1.0
    assert data["errors"] == []
    for key in ("per_field_accuracy", "refusal_correctness", "input_tokens", "output_tokens",
                "cost_usd", "p50_latency_s", "p95_latency_s", "model", "provider"):
        assert key in data
    assert "Exact match" in md[0].read_text(encoding="utf-8") or "exact" in md[0].read_text(encoding="utf-8").lower()


def test_refusal_correctness_reported_for_text_tasks(tmp_path):
    run_evals.main(["--task", "lifecycle", "--out-dir", str(tmp_path)])
    data = json.loads(next(tmp_path.glob("*-lifecycle-scripted.json")).read_text(encoding="utf-8"))
    assert data["n"] == 15 and data["refusal_correctness"] == 1.0


def test_all_runs_every_task(tmp_path):
    assert run_evals.main(["--task", "all", "--limit", "1", "--out-dir", str(tmp_path)]) == 0
    assert {p.name.split("-", 3)[-1] for p in tmp_path.glob("*.json")} == {
        "nameplate-scripted.json", "copilot-scripted.json", "lifecycle-scripted.json"}


def test_limit_must_be_positive(tmp_path):
    with pytest.raises(SystemExit):
        run_evals.main(["--task", "copilot", "--limit", "0", "--out-dir", str(tmp_path)])
