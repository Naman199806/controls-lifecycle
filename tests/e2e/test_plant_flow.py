"""Cross-service flow, end to end, no network.

L5X upload through the HTTP API -> storeroom import -> spare matching -> copilot (FakeLLM).
If this breaks, a contract between packages broke: fix the contract, don't patch the test.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ai.features.copilot import answer
from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, ToolCall
from ai.features.copilot.tools import PlantContext
from parser import Device, import_storeroom_csv, match_installed_base

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "packages" / "parser" / "tests" / "fixtures"


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.delenv("INGEST_API_KEY", raising=False)
    monkeypatch.setenv("APP_ENV", "dev")
    from api.main import app

    return TestClient(app)


def _ingest(client, name: str) -> dict:
    data = (FIXTURES / name).read_bytes()
    r = client.post("/ingest/file", files={"file": (name, data)})
    assert r.status_code == 200, r.text
    return r.json()


def _devices(body: dict) -> list[Device]:
    return [Device(**d) for d in body["devices"]]


def test_every_format_returns_the_same_device_contract(client):
    keys = None
    for name in ("sample_controller.L5X", "s7_1500_line4.aml", "gx_iqr_utf8.csv"):
        body = _ingest(client, name)
        assert body["devices"], name
        assert any(d["is_controller"] for d in body["devices"]), name
        these = {frozenset(d) for d in body["devices"]}
        assert len(these) == 1, f"{name}: devices have inconsistent fields"
        keys = keys or these
        assert these == keys, f"{name}: device fields differ from other formats"


def test_l5x_to_storeroom_to_copilot(client):
    devices = _devices(_ingest(client, "sample_controller.L5X"))
    items = import_storeroom_csv(FIXTURES / "storeroom_basic.csv").items
    matches = {m.device_name: m for m in match_installed_base(devices, items)}

    # Installed ENBT is series A; stock is series B -> flagged, never counted as a spare.
    assert matches["ENET_1"].match_type == "series_mismatch"
    assert matches["DI_Slot2"].match_type == "exact"

    ctx = PlantContext(devices=devices, items=items, matches=list(matches.values()))
    llm = FakeLLM([
        LLMResponse(tool_calls=[ToolCall(id="t1", name="spares_for",
                                         input={"device_name": "ENET_1"})],
                    stop_reason="tool_use"),
        LLMResponse(text="ENET_1 has no valid spare: stock is series B, installed is series A."),
    ])
    result = answer(llm, "Do we have a spare for ENET_1?", ctx)

    assert "ENET_1" in result.citations
    tool_payload = llm.calls[1]["messages"][-1].tool_results[0].content
    assert json.loads(tool_payload)  # tool results are valid JSON for the model
