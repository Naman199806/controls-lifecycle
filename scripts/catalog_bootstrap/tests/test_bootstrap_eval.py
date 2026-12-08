"""Eval: precision/recall of status + successor extraction on synthetic pages (FakeLLM, fake fetcher)."""
from __future__ import annotations

import bootstrap_fakes  # noqa: F401  (first: puts the repo root on sys.path)

import pytest

from scripts.catalog_bootstrap import evaluate


def test_eval_set_is_synthetic_and_labelled():
    cases = evaluate.load_cases()
    assert len(cases) >= 25
    assert {"Rockwell Automation", "Siemens", "Mitsubishi Electric", "Atlas Copco", "FANUC", "KUKA",
            "Keyence", "SICK", "Festo", "Danfoss", "Mitutoyo", "Desoutter", "Parker Hannifin"} <= {
        c.vendor for c in cases}
    from scripts.catalog_bootstrap.seeds import VENDORS, part_categories
    assert all(c.vendor in VENDORS and c.category in part_categories() for c in cases)
    assert {"cpu", "equipment", "sensor", "pneumatic", "drive", "instrument", "tool", "hydraulic"} <= {
        c.category for c in cases}
    assert all(c.url.startswith("https://vendor.example/") for c in cases)
    assert any(c.label_status is None for c in cases)  # negatives are measured too


def test_gate_keeps_precision_perfect_on_the_fake_set():
    report = evaluate.run_eval(evaluate.load_cases(), evaluate.scripted_llm)
    assert report.status.precision == 1.0
    assert report.status.recall == pytest.approx(16 / 24)
    assert report.successors.precision == 1.0
    assert report.successors.recall == pytest.approx(11 / 16)
    by_id = {row.case_id: row for row in report.rows}
    assert by_id["c10"].predicted_successors == ["6ES7214-1AG40-0XB0"]  # invented one dropped
    assert by_id["c06"].predicted_status is None  # paraphrased quote never reaches the queue
    assert by_id["c09"].predicted_status is None and by_id["c09"].correct
    # equipment: spaced model names, end of service / last time buy wording, invented dates dropped
    assert by_id["e01"].correct and by_id["e01"].predicted_successors == ["GA37VSDS"]
    assert by_id["e03"].predicted_status == "end_of_life" and by_id["e03"].correct
    assert by_id["e05"].predicted_status == "end_of_life" and by_id["e05"].predicted_successors == ["MICROSCAN3CORE"]
    assert by_id["e11"].correct and any("end_of_service_date" in r for r in by_id["e11"].reasons)
    assert by_id["e13"].predicted_status is None and by_id["e13"].correct


def test_report_scores_each_category():
    report = evaluate.run_eval(evaluate.load_cases(), evaluate.scripted_llm)
    cats = report.by_category
    assert {"cpu", "equipment", "sensor", "pneumatic", "drive", "instrument", "tool", "hydraulic"} <= set(cats)
    assert all(s.precision == 1.0 for s in cats.values())
    assert (cats["pneumatic"].tp, cats["pneumatic"].fn) == (1, 0)
    assert cats["tool"].recall == 0.0  # the only tool case is a paraphrase: rejected, never guessed
    assert cats["equipment"].recall == pytest.approx(3 / 4)
    assert sum(s.tp for s in cats.values()) == report.status.tp
    text = report.text()
    assert "by category" in text and "equipment" in text and "pneumatic" in text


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
