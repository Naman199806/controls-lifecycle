"""Eval: precision/recall of status + successor extraction on synthetic pages (FakeLLM, fake fetcher)."""
from __future__ import annotations

import bootstrap_fakes  # noqa: F401  (first: puts the repo root on sys.path)

import pytest

from scripts.catalog_bootstrap import evaluate


def test_eval_set_is_synthetic_and_labelled():
    cases = evaluate.load_cases()
    assert len(cases) >= 10
    assert {c.vendor for c in cases} == {"Rockwell Automation", "Siemens", "Mitsubishi Electric"}
    assert all(c.url.startswith("https://vendor.example/") for c in cases)
    assert any(c.label_status is None for c in cases)  # negatives are measured too


def test_gate_keeps_precision_perfect_on_the_fake_set():
    report = evaluate.run_eval(evaluate.load_cases(), evaluate.scripted_llm)
    assert report.status.precision == 1.0
    assert report.status.recall == pytest.approx(0.6)
    assert report.successors.precision == 1.0
    assert report.successors.recall == pytest.approx(4 / 6)
    by_id = {row.case_id: row for row in report.rows}
    assert by_id["c10"].predicted_successors == ["6ES7214-1AG40-0XB0"]  # invented one dropped
    assert by_id["c06"].predicted_status is None  # paraphrased quote never reaches the queue
    assert by_id["c09"].predicted_status is None and by_id["c09"].correct


def test_score_counts():
    s = evaluate.Score()
    s.add_status("discontinued", "discontinued")
    s.add_status("active", "discontinued")  # wrong: one FP and one FN
    s.add_status(None, "active")
    s.add_status(None, None)
    assert (s.tp, s.fp, s.fn) == (1, 1, 2)
    assert s.precision == 0.5 and s.recall == pytest.approx(1 / 3)
    assert evaluate.Score().precision == 1.0 and evaluate.Score().recall == 1.0


def test_report_text_and_cli(capsys):
    assert evaluate.main([]) == 0
    out = capsys.readouterr().out
    assert "status" in out and "precision 1.00" in out and "c11" in out


def test_live_mode_uses_the_given_client(monkeypatch):
    from ai.core.fake import FakeLLM
    from ai.core.llm import LLMResponse

    cases = evaluate.load_cases()[:2]
    fake = FakeLLM([LLMResponse(text='{"status": null}') for _ in cases])
    report = evaluate.run_eval(cases, lambda case: fake)
    assert len(fake.calls) == 2 and report.status.recall == 0.0
