"""api.routes.data_retention and the late (replayed) upload of /collector/samples (brief 293), over a fake timeseries."""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace as N
from uuid import uuid4

import pytest
from store import timeseries as ts

from api.routes import collector_ingest, data_retention
from cov267_api import install_session, make_client
from v3_harness import principal

MACHINE = uuid4()


@pytest.fixture
def env(monkeypatch):
    state = {"raw": 30, "minute": 395, "hour": None, "default": True}

    monkeypatch.setattr(ts, "get_retention", lambda s: N(raw_days=state["raw"], minute_days=state["minute"],
                                                         hour_days=state["hour"], is_default=state["default"]))

    def set_(s, *, raw_days, minute_days, hour_days):
        state.update(raw=raw_days, minute=minute_days, hour=hour_days, default=False)

    monkeypatch.setattr(ts, "set_retention", set_)
    monkeypatch.setattr(ts, "trust_summary", lambda s: [{"data": "Raw readings", "kept": f"{state['raw']} days",
                                                         "detail": "d"}])
    seen = {}

    def backfill(s, kind, machine_id, items, **kw):
        seen["late"] = (kind, machine_id, len(items))
        return N(source_id=uuid4(), received=len(items), inserted=1, duplicates=1, expired=1, parameters={"T": uuid4()})

    monkeypatch.setattr(ts, "backfill_samples", backfill)
    install_session(monkeypatch)
    c, who = make_client(data_retention.router, collector_ingest.router)
    who.current = principal(scopes=frozenset({"plant:read", "plant:write", "ingest:write"}))
    return c, who, seen


def test_get_and_put_retention(env):
    c, who, _ = env
    got = c.get("/settings/data-retention").json()
    assert (got["raw_days"], got["minute_days"], got["hour_days"], got["is_default"]) == (30, 395, None, True)
    assert got["lines"][0]["kept"] == "30 days"
    put = c.put("/settings/data-retention", json={"raw_days": 14, "minute_days": 400, "hour_days": 730}).json()
    assert (put["raw_days"], put["is_default"], put["lines"][0]["kept"]) == (14, False, "14 days")


@pytest.mark.parametrize("body", [{"raw_days": 0}, {"raw_days": 61}, {"minute_days": 29}, {"hour_days": 100},
                                  {"surprise": 1}])
def test_out_of_range_is_422(env, body):
    c, _, _ = env
    assert c.put("/settings/data-retention", json=body).status_code == 422


def test_a_reader_cannot_change_retention(env):
    c, who, _ = env
    who.current = principal(scopes=frozenset({"plant:read"}))
    assert c.get("/settings/data-retention").status_code == 200
    assert c.put("/settings/data-retention", json={"raw_days": 7}).status_code == 403


def test_a_late_upload_goes_through_backfill(env):
    c, _, seen = env
    body = {"source": "opcua", "machine_id": str(MACHINE), "late": True,
            "samples": [{"tag": "T", "ts": datetime(2026, 12, 1, tzinfo=timezone.utc).isoformat(), "value": 1.0},
                        {"tag": "T", "ts": datetime(2026, 12, 1, 0, 1, tzinfo=timezone.utc).isoformat(), "value": 2.0},
                        {"tag": "T", "ts": datetime(2026, 12, 1, 0, 2, tzinfo=timezone.utc).isoformat(), "value": 3.0}]}
    r = c.post("/collector/samples", json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["received"], out["accepted"], out["duplicates"]) == (3, 1, 2) and out["parameters"][0]["tag"] == "T"
    assert seen["late"] == ("opcua", MACHINE, 3)
