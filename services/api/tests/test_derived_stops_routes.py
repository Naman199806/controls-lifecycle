"""Stops found in work orders routes (brief 149). No database, no network, no LLM: nothing is stored.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app."""
from __future__ import annotations

import json
from pathlib import Path

from api.routes import derived_stops as routes

REPO = Path(__file__).resolve().parents[3]
FIX = REPO / "packages" / "rules" / "tests" / "fixtures" / "stops_from_wo"
LINE = json.dumps(["Filler", "Capper", "Labeler", "Case packer"])


def client(scopes=frozenset({"ingest:write", "plant:write", "plant:read"})):
    from v3_harness import make_client, principal
    c, who = make_client(routes.router)
    who.current = principal(scopes=scopes)
    return c


def upload(name="maximo_style.csv", body=None, **fields):
    data = body if body is not None else (FIX / name).read_bytes()
    return {"files": {"file": (name, data, "text/csv")}, "data": {k: v for k, v in fields.items()}}


def test_find_returns_every_order_with_reasons_and_the_label():
    r = client().post("/derived-stops/find", **upload(line_assets=LINE))
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["label"] == "Stops found in work orders" and "Not a stop log" in b["not_a_stop_log"]
    assert b["format"] == "maximo" and b["line_checked"] is True
    assert b["work_orders"] == 7 and b["breakdown_orders"] == 5 and len(b["considered"]) == 7
    assert [s["ref"] for s in b["stops"]] == ["wo:WO1001+WO1006", "wo:WO1003", "wo:WO1004", "wo:WO1007"]
    assert b["method_counts"] == {"downtime_field": 1, "started_completed": 1, "opened_completed_capped": 1,
                                  "no_end": 1}
    boiler = next(c for c in b["considered"] if c["work_order_id"] == "WO1005")
    assert boiler["is_breakdown"] is False and any(x["rule"] == "asset_not_on_line" for x in boiler["reasons"])
    assert len(b["file_sha256"]) == 64


def test_find_maintainx_and_fiix_detected():
    c = client()
    assert c.post("/derived-stops/find", **upload("maintainx_style.csv")).json()["format"] == "maintainx"
    b = c.post("/derived-stops/find", **upload("fiix_style.csv", cap_minutes="240")).json()
    assert b["format"] == "fiix" and b["cap_minutes"] == 240 and b["line_checked"] is False
    f1 = next(s for s in b["stops"] if s["ref"] == "wo:F-1")
    assert f1["minutes"] == 240.0 and f1["capped"] is True


def test_confirm_reruns_the_rules_and_returns_the_impact_shape():
    r = client().post("/derived-stops/confirm", **upload(
        line_assets=LINE, excluded_refs=json.dumps(["wo:WO1004", "wo:GONE"]), reviewed_by="Dana (planner)"))
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["excluded_refs"] == ["wo:WO1004"] and b["unknown_refs"] == ["wo:GONE"]
    assert [s["ref"] for s in b["impact_stops"]] == ["wo:WO1001+WO1006", "wo:WO1003", "wo:WO1007"]
    assert set(b["impact_stops"][0]) == {"ref", "machine", "start", "end", "fault_code"}
    assert b["impact_stops"][2]["end"] is None
    assert b["method_note"].startswith("Stops found in work orders (3 stops, not a stop log)")
    assert b["reviewed_by"] == "Dana (planner)" and b["stored"] is False


def test_confirm_needs_a_person():
    c = client()
    assert c.post("/derived-stops/confirm", **upload()).status_code == 422
    assert c.post("/derived-stops/confirm", **upload(reviewed_by="   ")).status_code == 422


def test_validation():
    c = client()
    assert c.post("/derived-stops/find", **upload("x.xlsx", body=b"a")).status_code == 415
    assert c.post("/derived-stops/find", **upload(line_assets="Filler")).status_code == 422
    assert c.post("/derived-stops/find", **upload(line_assets=json.dumps([1]))).status_code == 422
    assert c.post("/derived-stops/find", **upload(cap_minutes="0")).status_code == 422
    assert c.post("/derived-stops/find", **upload(cap_minutes="ten")).status_code == 422
    assert c.post("/derived-stops/find", **upload(format="sap")).status_code == 422
    assert c.post("/derived-stops/find", **upload(column_map="[")).status_code == 422


def test_unreadable_export_is_a_clean_422_with_code():
    r = client().post("/derived-stops/find", **upload("odd.csv", body=b"foo,bar\n1,2\n"))
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "PARSER_WORKORDERS_INVALID"



# ---- the web app's offline sample is this route's real answer -----------------------------------------

WEB_SAMPLE = REPO / "apps" / "web" / "features" / "derived-stops" / "sample-found.json"


def _sample_found() -> dict:
    opts = {"format": None, "column_map": None, "day_first": None, "cap_minutes": 480,
            "line_assets": json.loads(LINE)}
    return routes._found((FIX / "maximo_style.csv").read_bytes(), opts).model_dump(mode="json")


def test_web_sample_matches_the_rules(monkeypatch):
    """Rewrite with DERIVED_STOPS_REGEN=1 after changing the rules or the fixture."""
    import os
    got = _sample_found()
    if os.environ.get("DERIVED_STOPS_REGEN"):
        WEB_SAMPLE.write_text(json.dumps(got, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    assert json.loads(WEB_SAMPLE.read_text(encoding="utf-8")) == got
