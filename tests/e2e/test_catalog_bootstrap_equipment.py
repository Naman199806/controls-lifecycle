"""E2E: catalog bootstrap for non-PLC equipment (brief 67).

Seed list (Atlas Copco compressors) -> allowlisted vendor URL -> polite fetch -> worker research job
-> review queue proposal with quote, source and verified event dates. Never the catalog.
Synthetic vendor pages, a scripted model, in-memory store fakes, no network.
"""
from __future__ import annotations

import io
import json
import re
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in __import__("sys").path:
    __import__("sys").path.insert(0, str(ROOT))

MODEL = "claude-sonnet-5-5"  # priced in the default table, so the cap is enforceable
TENANT = "00000000-0000-0000-0000-0000000000f1"
USER = "00000000-0000-0000-0000-0000000000f2"
SEARCH = re.compile(r"https://www\.atlascopco\.com/en-us/search\?q=(.+)")


def display(seed: str) -> str:
    """How the synthetic vendor page writes a model: GA11VSD+ -> GA 11 VSD+."""
    m = re.fullmatch(r"([A-Z]+)(\d+)(.*)", seed)
    return " ".join(x for x in m.groups() if x) if m else seed


class AtlasCopcoWeb:
    """Synthetic atlascopco.com: an end-of-service notice per model, permissive robots.txt."""

    def __init__(self):
        self.calls: list[str] = []

    def fetch(self, url):
        from ai.features.lifecycle_research import FetchedPage

        self.calls.append(url)
        now = datetime.now(timezone.utc)
        if url.endswith("/robots.txt"):
            return FetchedPage(url, 200, "User-agent: *\nDisallow: /admin\n", now)
        m = SEARCH.fullmatch(url)
        if not m:
            raise AssertionError(f"unexpected fetch {url}")
        name = display(unquote(m.group(1)))
        return FetchedPage(url, 200, (
            f"Compressor support. The {name} compressor reached end of service on 31.12.2024. "
            f"Successor: {name}s. Spare parts remain available for 5 years."), now)


class ScriptedModel:
    def __init__(self):
        self.calls = 0
        self.systems: list[str] = []

    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        from ai.core.llm import LLMResponse, Usage

        self.calls += 1
        self.systems.append(system)
        prompt = messages[-1].text
        url = re.search(r"### SOURCE (\S+)", prompt).group(1)
        name = re.search(r"The (.+?) compressor reached", prompt).group(1)
        return LLMResponse(model=MODEL, usage=Usage(1800, 160), text=json.dumps({
            "status": "end_of_life", "status_date": None, "end_of_sale_date": None,
            "end_of_service_date": "2024-12-31", "last_time_buy_date": "2023-06-30",  # LTB is invented
            "successor_catalog_numbers": [f"{name}s"], "source_url": url,
            "supporting_quote": f"The {name} compressor reached end of service on 31.12.2024.",
            "confidence": 0.85}))


class Docs:
    def __init__(self):
        self.blobs = {}

    def put(self, ref, tenant_id, data):
        self.blobs[(tenant_id, ref)] = data

    def get(self, ref, tenant_id):
        from jobqueue.errors import DocumentNotFound

        if (tenant_id, ref) not in self.blobs:
            raise DocumentNotFound("missing")
        return self.blobs[(tenant_id, ref)]


@pytest.fixture(autouse=True)
def env(monkeypatch):
    from worker import deps

    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_MODEL", MODEL)
    monkeypatch.delenv("AI_PRICE_TABLE", raising=False)
    yield
    deps.configure()
    from jobqueue.status import set_store
    set_store(None)


@pytest.fixture
def fake_store(monkeypatch):
    import store
    from worker import jobs_lifecycle

    state = SimpleNamespace(proposals=[], call_log=[], catalog_writes=[])

    @contextmanager
    def tenant_session(engine, tenant_id, user_id):
        yield SimpleNamespace(tenant_id=tenant_id, user_id=user_id)

    @contextmanager
    def service_session(engine):
        yield SimpleNamespace(role="service")

    class Extractions:
        def propose(self, s, **kw):
            state.proposals.append(dict(tenant_id=s.tenant_id, **kw))
            return SimpleNamespace(id=uuid.uuid4())

    class CallLog:
        def record(self, s, **kw):
            state.call_log.append(kw)
            return uuid.uuid4()

    class Catalog:
        def __getattr__(self, name):
            state.catalog_writes.append(name)
            raise AssertionError(f"bootstrap touched store.catalog.{name}")

    monkeypatch.setattr(jobs_lifecycle, "_store_engine", lambda: object())
    monkeypatch.setattr(store, "tenant_session", tenant_session)
    monkeypatch.setattr(store, "service_session", service_session)
    monkeypatch.setattr(store, "extractions", Extractions())
    monkeypatch.setattr(store, "llm_call_log", CallLog())
    monkeypatch.setattr(store, "catalog", Catalog())
    return state


def test_equipment_vendor_batch_lands_in_review_queue(fake_store, tmp_path):
    from scripts.catalog_bootstrap import cli

    web, model, docs = AtlasCopcoWeb(), ScriptedModel(), Docs()
    cp = tmp_path / "cp.jsonl"

    def bootstrap(argv):
        out = io.StringIO()
        wiring = cli.Wiring(llm_factory=lambda: model, web=web, documents=docs,
                            confirmed=lambda vendor: {"GA11VSD+"},  # already in the catalog: skipped
                            clock=lambda: 0.0, sleep=lambda s: None)
        return cli.main(argv, wiring, out=out), out.getvalue()

    code, out = bootstrap(["--vendor", "atlas-copco", "--limit", "2", "--checkpoint", str(cp)])
    assert code == 0 and "DRY RUN" in out and "1 already confirmed" in out
    assert "By category: equipment 2" in out and "not yet checked by hand: Atlas Copco" in out
    assert web.calls == [] and model.calls == 0

    code, out = bootstrap(["--vendor", "atlas-copco", "--limit", "2", "--max-spend-usd", "0.50", "--yes-spend",
                           "--tenant-id", TENANT, "--user-id", USER, "--checkpoint", str(cp)])
    assert code == 0, out
    assert "2 proposals waiting in the review queue" in out
    assert "equipment" in model.systems[0] and "end_of_service_date" in model.systems[0]

    payloads = [p["payload"] for p in fake_store.proposals]
    assert [p["catalog_number"] for p in payloads] == ["GA15VSD+", "GA18VSD+"]
    for p, prop in zip(payloads, fake_store.proposals):
        assert prop["tenant_id"] == TENANT and prop["target_table"] == "lifecycle_record"
        assert p["manufacturer"] == "Atlas Copco" and p["verified"] is True
        assert p["lifecycle_status"] == "end_of_life"
        assert p["source_url"].startswith("https://www.atlascopco.com/en-us/search?q=")
        assert p["end_of_service_date"] == "2024-12-31"  # stated on the page as 31.12.2024
        assert p["last_time_buy_date"] is None  # invented by the model: dropped
        assert p["successor_catalog_numbers"] == [p["catalog_number"] + "S"]
        assert [e.kind for e in prop["evidence"]] == ["text_span", "url"]
    assert fake_store.catalog_writes == []
    assert [r["feature"] for r in fake_store.call_log] == ["lifecycle_research"] * 2
    assert web.calls.count("https://www.atlascopco.com/robots.txt") == 1
