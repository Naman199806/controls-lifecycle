"""CLI guards and dry run. The full live path (worker job -> review queue) is in tests/e2e."""
from __future__ import annotations

import bootstrap_fakes  # noqa: F401  (first: puts the repo root on sys.path)

import io

import pytest
from ai.core.fake import FakeLLM

from scripts.catalog_bootstrap import cli

TENANT = "00000000-0000-0000-0000-0000000000c1"
USER = "00000000-0000-0000-0000-0000000000c2"


class Web:
    def __init__(self):
        self.calls = []

    def fetch(self, url):
        self.calls.append(url)
        raise AssertionError("dry run must not fetch")


@pytest.fixture
def wiring():
    llm = FakeLLM([])
    w = cli.Wiring(llm_factory=lambda: llm, web=Web(), confirmed=lambda vendor: set())
    w.llm = llm
    return w


@pytest.fixture(autouse=True)
def priced(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_MODEL", "claude-sonnet-5-5")  # any priced model id works for the estimate
    monkeypatch.delenv("AI_PRICE_TABLE", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)


def run(argv, wiring):
    out = io.StringIO()
    code = cli.main(argv, wiring, out=out)
    return code, out.getvalue()


def test_dry_run_is_the_default_and_spends_nothing(wiring, tmp_path):
    cp = tmp_path / "cp.jsonl"
    code, out = run(["--vendor", "siemens", "--limit", "5", "--checkpoint", str(cp)], wiring)
    assert code == 0
    assert "DRY RUN" in out and "5 parts to research" in out and "Estimated model cost" in out
    assert wiring.web.calls == [] and wiring.llm.calls == [] and not cp.exists()


def test_dry_run_skips_confirmed_parts(wiring, tmp_path):
    wiring.confirmed = lambda vendor: {"1756-L61", "1756-L62"} if vendor == "Rockwell Automation" else set()
    code, out = run(["--vendor", "rockwell", "--limit", "0", "--checkpoint", str(tmp_path / "c")], wiring)
    assert code == 0 and "2 already confirmed" in out


def test_dry_run_without_database_says_so(tmp_path):
    w = cli.Wiring(llm_factory=lambda: FakeLLM([]), web=Web())
    code, out = run(["--limit", "1", "--checkpoint", str(tmp_path / "c")], w)
    assert code == 0 and "No database" in out


@pytest.mark.parametrize("extra,msg", [
    ([], "max-spend-usd"),
    (["--max-spend-usd", "0"], "max-spend-usd"),
    (["--max-spend-usd", "1"], "tenant-id"),
    (["--max-spend-usd", "1", "--tenant-id", "nope", "--user-id", USER], "tenant-id"),
])
def test_live_run_guards(wiring, tmp_path, extra, msg):
    code, out = run(["--yes-spend", "--limit", "1", "--checkpoint", str(tmp_path / "c")] + extra, wiring)
    assert code == cli.EXIT_USAGE and msg in out
    assert wiring.web.calls == [] and wiring.llm.calls == []


def test_unpriced_model_cannot_spend(wiring, tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_MODEL", "some-unpriced-model")
    code, out = run(["--yes-spend", "--max-spend-usd", "1", "--tenant-id", TENANT, "--user-id", USER,
                     "--limit", "1", "--checkpoint", str(tmp_path / "c")], wiring)
    assert code == cli.EXIT_USAGE and "price" in out


def test_price_table_override_prices_any_model(wiring, tmp_path, monkeypatch):
    table = tmp_path / "prices.json"
    table.write_text('{"gpt-test": {"input": 1.0, "output": 2.0}}')
    monkeypatch.setenv("AI_PRICE_TABLE", str(table))
    code, out = run(["--model", "gpt-test", "--limit", "1", "--checkpoint", str(tmp_path / "c")], wiring)
    assert code == 0 and "no price" not in out


def test_existing_checkpoint_needs_resume(wiring, tmp_path):
    cp = tmp_path / "cp.jsonl"
    cp.write_text('{"key": "Siemens|X", "outcome": "proposed", "cost_usd": 0.1}\n')
    code, out = run(["--yes-spend", "--max-spend-usd", "1", "--tenant-id", TENANT, "--user-id", USER,
                     "--checkpoint", str(cp)], wiring)
    assert code == cli.EXIT_USAGE and "--resume" in out


def test_unknown_vendor_is_a_usage_error(wiring, tmp_path):
    code, out = run(["--vendor", "Allen-Bradley", "--checkpoint", str(tmp_path / "c")], wiring)
    assert code == cli.EXIT_USAGE and "unknown vendor" in out


def test_dry_run_for_equipment_vendors_shows_categories_and_unchecked_templates(wiring, tmp_path):
    code, out = run(["--vendor", "fanuc", "--vendor", "atlas-copco", "--limit", "0",
                     "--checkpoint", str(tmp_path / "c")], wiring)
    assert code == 0, out
    assert "FANUC" in out and "Atlas Copco" in out and "Siemens" not in out
    assert "By category:" in out and "equipment" in out and "tool" in out
    assert "URL templates not yet checked by hand: Atlas Copco, FANUC" in out
    assert wiring.web.calls == [] and wiring.llm.calls == []


def test_live_run_still_needs_the_cap_for_equipment_vendors(wiring, tmp_path):
    code, out = run(["--vendor", "keyence", "--yes-spend", "--tenant-id", TENANT, "--user-id", USER,
                     "--checkpoint", str(tmp_path / "c")], wiring)
    assert code == cli.EXIT_USAGE and "--max-spend-usd" in out
    assert wiring.web.calls == [] and wiring.llm.calls == []
