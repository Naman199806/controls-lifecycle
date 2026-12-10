"""What changed routes (brief 157). No database, no network: the store reads are replaced by synthetic records,
and AI is a FakeLLM. The real store reads are covered by tests/e2e/test_what_changed.py on Postgres.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from uuid import UUID

import pytest
from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from rules import what_changed as wc
from rules.impact import ImpactStop

from api.routes import what_changed as routes

LINE = UUID("00000000-0000-0000-0000-000000000157")
TODAY = date(2026, 12, 10)
WEEK = datetime(2026, 12, 4, tzinfo=timezone.utc)
BASE = datetime(2026, 11, 6, tzinfo=timezone.utc)
PLC = wc.WhatChangedPlcChange(ref="plc_change:p1", machine="Filler", at=datetime(2026, 12, 3, 15, tzinfo=timezone.utc),
                              rungs=(14,), by="J. Diaz")


def _stops():
    out = []
    for machine, fault, per_week, week_n, mins, hour in (("Filler", "E-101", 2, 6, 30, 8), ("Capper", "S-02", 4, 3, 38, 14)):
        for wk in range(4):
            for i in range(per_week):
                t = BASE + timedelta(days=7 * wk + i, hours=hour)
                out.append(ImpactStop(start=t, end=t + timedelta(minutes=mins), machine=machine, fault_code=fault,
                                      ref=f"downtime_event:{machine}{t:%m%d}"))
        for i in range(week_n):
            t = WEEK + timedelta(days=i, hours=hour)
            m = 37 if machine == "Capper" and i == 2 else mins          # 38 + 38 + 37 = 113 min
            out.append(ImpactStop(start=t, end=t + timedelta(minutes=m), machine=machine, fault_code=fault,
                                  ref=f"downtime_event:{machine}{t:%m%d}"))
    return out


@pytest.fixture
def seen():
    return {}


@pytest.fixture
def client(monkeypatch, seen):
    from v3_harness import make_client, principal

    def fake_load(principal_, line_id, as_of):
        seen["as_of"] = as_of
        r = wc.compute(as_of=as_of, stops=_stops(), plc_changes=[PLC], line="Line 2")
        out = routes.WhatChangedOut(line_id=line_id, line="Line 2", plant="Akron", stops_from="stops",
                                    stops_from_label=routes.SOURCE_LABEL["stops"], result=r,
                                    machine_ids={"Filler": "m-1"}, sources=[
                                        routes.WhatChangedSourceOut(key="stops", label="Stops from the line's stop log",
                                                                    rows=33),
                                        routes.WhatChangedSourceOut(key="plc_changes", label="PLC program changes",
                                                                    rows=1),
                                        routes.WhatChangedSourceOut(key="part_swaps",
                                                                    label="Work orders that recorded a part", rows=0)])
        return out, r

    monkeypatch.setattr(routes, "_load", fake_load)
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_what_changed_today] = lambda: TODAY
    c.app.dependency_overrides[routes.get_card_llm] = lambda: None
    who.current = principal(scopes=frozenset({"plant:read", "ai:use"}))
    c.who = who
    return c


def test_what_changed_returns_the_card_changes_and_drivers(client, seen):
    r = client.get(f"/lines/{LINE}/what-changed")
    assert r.status_code == 200, r.text
    b = r.json()
    assert seen["as_of"] == TODAY
    card = b["result"]["card"]
    assert card["text"] == ("Downtime up 38% (212 to 293 min): Filler E-101 tripled after a PLC change on Dec 3 "
                            "(rung 14, by J. Diaz).")
    assert card["label"] == "Rule result"
    first = b["result"]["changes"][0]
    assert first["key"] == "line|downtime" and [d["kind"] for d in first["drivers"]] == ["fault_code", "plc_change"]
    assert "Nothing is written to a PLC" in b["read_only_note"]


def test_as_of_is_checked(client, seen):
    assert client.get(f"/lines/{LINE}/what-changed", params={"as_of": "2026-12-11"}).status_code == 422
    assert client.get(f"/lines/{LINE}/what-changed", params={"as_of": "2025-01-01"}).status_code == 422
    assert client.get(f"/lines/{LINE}/what-changed", params={"as_of": "2026-12-09"}).status_code == 200
    assert seen["as_of"] == date(2026, 12, 9)


def test_suggestion_for_brief_154(client):
    b = client.get(f"/lines/{LINE}/what-changed/suggestion").json()
    s = b["suggestion"]
    assert s["kind"] == "what_changed" and s["action_href"] == f"/lines/{LINE}"
    assert s["dedupe_key"] == "what_changed|LINE 2|line|downtime|2026-12-10" and "plc_change:p1" in s["cites"]


def test_phrase_without_a_provider_is_the_rule_text(client):
    b = client.post(f"/lines/{LINE}/what-changed/phrase").json()
    assert b["label"] == "Rule result" and b["ai_status"] == "not_configured" and b["text"] == b["rule_text"]


def test_phrase_with_ai_is_labelled_and_checked(client):
    text = "Filler fault E-101 tripled this week; a PLC change to rung 14 by J. Diaz on Dec 3 came just before."
    llm = FakeLLM([LLMResponse(text=json.dumps({"text": text, "cites": ["plc_change:p1"]}),
                               usage=Usage(input_tokens=10, output_tokens=5), model="fake-1")])
    client.app.dependency_overrides[routes.get_card_llm] = lambda: llm
    b = client.post(f"/lines/{LINE}/what-changed/phrase").json()
    assert b["label"] == "AI suggestion · needs review" and b["ai_status"] == "ok" and b["text"] == text
    assert b["cites"] == ["plc_change:p1"] and b["rule_text"].startswith("Downtime up ")


def test_phrase_needs_ai_use(client):
    from v3_harness import principal
    client.who.current = principal(scopes=frozenset({"plant:read"}))
    assert client.post(f"/lines/{LINE}/what-changed/phrase").status_code == 403
    assert client.get(f"/lines/{LINE}/what-changed").status_code == 200


def test_rungs_from_a_stored_diff_summary():
    summary = {"rungs": [
        {"kind": "rung", "change": "changed", "after_number": 14, "citation": "MainProgram/Faults rung 14"},
        {"kind": "rung", "change": "removed", "before_number": 9, "citation": "MainProgram/Faults rung 9 (removed)"},
        {"kind": "rung", "change": "comment", "after_number": 2, "noise": True, "citation": "x"},
        {"kind": "line", "change": "changed", "after_number": 5, "citation": "ST line 5"}]}
    assert routes._rungs(summary) == ((14, 9), ("MainProgram/Faults rung 14", "MainProgram/Faults rung 9 (removed)"))
    assert routes._rungs(None) == ((), ())


WEB_SAMPLE = (__import__("pathlib").Path(__file__).resolve().parents[3] / "apps" / "web" / "features" / "what-changed"
              / "sample.json")


def test_web_sample_matches_the_rules(client):
    """The offline card in the web app is this route's real answer. Rewrite with WHAT_CHANGED_REGEN=1."""
    import os
    got = client.get(f"/lines/{LINE}/what-changed").json()
    if os.environ.get("WHAT_CHANGED_REGEN"):
        WEB_SAMPLE.write_text(json.dumps(got, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    assert json.loads(WEB_SAMPLE.read_text(encoding="utf-8")) == got
