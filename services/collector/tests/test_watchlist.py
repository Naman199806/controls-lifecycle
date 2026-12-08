"""Collector watch list (brief 91): fetch over HTTP, turn into read-only tag subscriptions."""
from __future__ import annotations

from uuid import UUID

import httpx
import pytest

from collector.errors import CollectorConfigError
from collector.opcua.config import OpcuaConfig, TagMap
from collector.watchlist import WatchTag, WatchlistSync, fetch_watchlist, watch_tag_maps, with_watchlist

M1 = UUID("0190d0a8-6a1e-7c2b-9a3e-000000000001")


def client(items_by_call):
    calls = iter(items_by_call)

    def handler(req: httpx.Request):
        assert req.method == "GET" and req.url.path == "/collector/watchlist"
        nxt = next(calls)
        if isinstance(nxt, int):
            return httpx.Response(nxt)
        return httpx.Response(200, json={"items": nxt})
    return httpx.Client(base_url="https://api.test", transport=httpx.MockTransport(handler))


def test_fetch_and_map():
    http = client([[{"tag": "Filler.Motor.Fault", "reason": "fault_trace", "expires_at": "2026-12-08T07:00:00Z"},
                    {"tag": "Fill weight", "reason": "manual", "expires_at": None}]])
    got = fetch_watchlist(http, M1)
    assert [w.tag for w in got] == ["Filler.Motor.Fault", "Fill weight"]
    assert got[0].expires_at.tzinfo is not None and got[1].expires_at is None
    configured = [TagMap("ns=2;s=Filler3.FillWeight", M1, "Fill weight", "g")]
    maps = watch_tag_maps(got + got, "ns=2;s={tag}", configured)
    assert maps == [TagMap("ns=2;s=Filler.Motor.Fault", M1, "Filler.Motor.Fault")]      # configured tag kept as is
    cfg = OpcuaConfig(endpoint="opc.tcp://x:4840", tags=tuple(configured))
    cfg2 = with_watchlist(cfg, got, "ns=2;s={tag}")
    assert [t.tag for t in cfg2.tags] == ["Fill weight", "Filler.Motor.Fault"] and cfg.tags == tuple(configured)
    assert with_watchlist(cfg, [], "ns=2;s={tag}") is cfg


def test_fetch_errors():
    with pytest.raises(CollectorConfigError):
        fetch_watchlist(client([401]), M1)


def test_sync_detects_changes_and_survives_outages():
    a = {"tag": "A", "reason": "manual"}
    b = {"tag": "B", "reason": "hmi"}
    sync = WatchlistSync(client([[a], [a], [a, b], 503]), [M1])
    assert sync.refresh() is True
    assert sync.refresh() is False
    assert sync.refresh() is True and [w.tag for w in sync.current] == ["A", "B"]
    assert sync.refresh() is False and [w.tag for w in sync.current] == ["A", "B"]     # outage keeps the list
    assert isinstance(sync.current[0], WatchTag)
