"""Risk scoring end to end, no network.

L5X upload -> storeroom import -> spare matching -> POST /risk/devices -> machine roll-up.
The risk score is a planning signal; it never says a part is compatible or safe to install.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from parser import import_storeroom_csv, match_installed_base
from parser import Device

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "packages" / "parser" / "tests" / "fixtures"


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.delenv("INGEST_API_KEY", raising=False)
    monkeypatch.setenv("APP_ENV", "dev")
    from api.main import app
    from api.routes.risk import router as risk_router

    if not any(getattr(r, "path", None) == "/risk/devices" for r in app.routes):
        app.include_router(risk_router)  # until main.py wires it (see PR integration notes)
    return TestClient(app)


def test_l5x_to_storeroom_to_risk(client):
    r = client.post("/ingest/file", files={"file": ("sample_controller.L5X",
                                                     (FIXTURES / "sample_controller.L5X").read_bytes())})
    assert r.status_code == 200, r.text
    raw = r.json()["devices"]
    devices = [Device(**d) for d in raw]
    items = import_storeroom_csv(FIXTURES / "storeroom_basic.csv").items
    matches = {m.device_name: m for m in match_installed_base(devices, items)}

    status = {"ENET_1": "end_of_life"}
    payload = {"items": [
        {"device": d, "lifecycle_status": status.get(d["name"], "active"),
         "match": {"match_type": matches[d["name"]].match_type,
                   "qty_available": matches[d["name"]].qty_available},
         "criticality": 4}
        for d in raw]}
    r = client.post("/risk/devices", json=payload)
    assert r.status_code == 200, r.text
    body = r.json()

    by_name = {s["device_name"]: s for s in body["scores"]}
    assert set(by_name) == {d["name"] for d in raw}
    # ENET_1: end_of_life 30 + series_mismatch 15 = 45, x1.2 = 54 -> high
    enet = by_name["ENET_1"]
    assert enet["score"] == 54 and enet["band"] == "high"
    assert sum(f["points"] for f in enet["factors"]) == enet["score"]
    assert by_name["DI_Slot2"]["band"] == "low"

    m = body["machine"]
    assert m["device_count"] == len(raw) and sum(m["counts"].values()) == len(raw)
    assert m["max_score"] == max(s["score"] for s in body["scores"])
    assert m["weights_version"] == "risk-1.1.0"
    assert all(s["weights_version"] == "risk-1.1.0" for s in body["scores"])
    assert len(m["top_drivers"]) <= 5

    again = client.post("/risk/devices", json=payload)
    assert again.json() == body  # deterministic
