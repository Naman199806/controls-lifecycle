"""PI Web API, Canary and MES REST sources against recorded (synthetic) JSON. GET only, no network."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from collector.sources import CanarySource, MesRestSource, PiWebApiSource, ReadOnlyHttp, SourceUnavailable
from collector.sources.http import ReadOnlyViolation

FIX = Path(__file__).parent / "fixtures"
PI = json.loads((FIX / "pi_recorded.json").read_text(encoding="utf-8"))
CANARY = json.loads((FIX / "canary_recorded.json").read_text(encoding="utf-8"))
UTC = timezone.utc


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, 10))


class Recorder:
    """A MockTransport that answers from recorded JSON and remembers every request (method, path, params)."""

    def __init__(self, routes):
        self.routes = routes
        self.seen: list[tuple[str, str, dict]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append((request.method, request.url.path, dict(request.url.params)))
        for (path, want), doc in self.routes.items():
            if request.url.path.endswith(path) and all(request.url.params.get(k) == v for k, v in want):
                return httpx.Response(200, json=doc)
        return httpx.Response(404, json={"error": "not recorded"})


def http(routes, base="https://pi.synth.test/piwebapi", headers=None):
    rec = Recorder(routes)
    return ReadOnlyHttp(base, headers=headers, transport=httpx.MockTransport(rec)), rec


def pi_source():
    h, rec = http({
        ("/dataservers", ()): PI["dataservers"],
        ("/dataservers/F1DSsynth/points", ()): PI["points"],
        ("/streams/P1state/value", ()): PI["value_state"],
        ("/streams/P1good/value", ()): PI["value_good"],
        ("/streams/P1good/recorded", ()): PI["recorded_good"],
    })
    return PiWebApiSource(h), rec


def test_pi_browse_read_and_poll():
    src, rec = pi_source()
    run(src.connect())
    nodes = run(src.browse())
    assert [(n.address, n.name) for n in nodes] == [("\\\\SYNTHPI\\Filler3.State", "Filler3.State"),
                                                    ("\\\\SYNTHPI\\Filler3.GoodCount", "Filler3.GoodCount")]
    state, good = run(src.read([n.address for n in nodes]))
    assert state.value == "Faulted" and state.ts == datetime(2026, 12, 1, 6, 30, tzinfo=UTC)   # digital state name
    assert good.value == 1500.0 and good.good
    got = run(src._changes([nodes[1].address], {}))
    assert [(v.value, v.ts.minute) for v in got] == [(1000.0, 0), (1200.0, 10)]                # bad value skipped
    assert {m for m, _p, _q in rec.seen} == {"GET"}


def test_pi_subscribe_polls_new_values_once():
    src, _rec = pi_source()
    run(src.browse())
    seen = []

    async def go():
        await src.subscribe(["\\\\SYNTHPI\\Filler3.GoodCount"], seen.append, period_ms=10)
        src.poll_seconds = 0.01
        await asyncio.sleep(0.2)
        await src.unsubscribe()

    src.poll_seconds = 0.01
    run(go())
    assert [v.value for v in seen] == [1000.0, 1200.0]                       # repeats of the same values dropped


def test_canary_browse_read_and_poll_with_token():
    h, rec = http({("/browseTags", ()): CANARY["browseTags"], ("/getLiveData", ()): CANARY["getLiveData"],
                   ("/getTagData", ()): CANARY["getTagData"]}, base="https://canary.synth.test/api/v2")
    src = CanarySource(h, api_token="synthetic-token")
    run(src.connect())
    nodes = run(src.browse())
    assert [n.address for n in nodes][:2] == ["Synth.Line1.Filler3.State", "Synth.Line1.Filler3.GoodCount"]
    state, good = run(src.read(["Synth.Line1.Filler3.State", "Synth.Line1.Filler3.GoodCount"]))
    assert (state.value, good.value) == (1, 1500)
    got = run(src._changes(["Synth.Line1.Filler3.GoodCount"], {}))
    assert [v.value for v in got] == [1000, 1200]                                             # q=0 is bad
    assert all(m == "GET" and q.get("apiToken") == "synthetic-token" for m, _p, q in rec.seen)


@pytest.mark.parametrize("profile,records,addr", [
    ("ignition", [{"tagPath": "[default]Line1/Filler3/State", "value": 1, "timestamp": 1796105400000}],
     "[default]Line1/Filler3/State"),
    ("factorytalk", [{"Name": "Line1.Filler3.State", "Value": 1, "TimeStamp": "2026-12-01T06:30:00Z"}],
     "Line1.Filler3.State"),
    ("generic", {"items": [{"address": "Filler3/State", "value": 1, "ts": "2026-12-01T06:30:00Z"}]}, "Filler3/State"),
])
def test_mes_rest_profiles(profile, records, addr):
    h, rec = http({("/export", ()): records}, base="https://mes.synth.test")
    src = MesRestSource(h, "/export", profile=profile, records_path="items" if profile == "generic" else None)
    run(src.connect())
    assert [n.address for n in run(src.browse())] == [addr]
    (v,) = run(src.read([addr]))
    assert v.value == 1 and v.good and v.ts.tzinfo is not None
    since = datetime(2026, 12, 1, 6, tzinfo=UTC)
    run(src._changes([addr], {addr: since}))
    assert rec.seen[-1][2] == {"since": since.isoformat()} and {m for m, _p, _q in rec.seen} == {"GET"}


def test_unreachable_and_error_answers_raise_source_unavailable():
    h, _ = http({}, base="https://mes.synth.test")
    with pytest.raises(SourceUnavailable):
        run(MesRestSource(h, "/missing").connect())

    def boom(_req):
        raise httpx.ConnectError("refused")
    dead = ReadOnlyHttp("https://pi.synth.test", transport=httpx.MockTransport(boom))
    with pytest.raises(SourceUnavailable):
        run(PiWebApiSource(dead).connect())


def test_read_only_http_has_get_only_and_refuses_other_verbs_at_the_transport():
    h, rec = http({("/x", ()): {}}, base="https://mes.synth.test")
    public = {n for n in dir(h) if not n.startswith("_")}
    assert public == {"get", "close", "base_url"}
    with pytest.raises(ReadOnlyViolation):
        h._c.post("/x", json={"write": 1})                  # even the hidden client cannot send a POST
    assert rec.seen == []
