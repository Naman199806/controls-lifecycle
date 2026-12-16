"""Changeover routes (brief 216): assembly without a database, validation, scopes, and the web demo's sample data.

The sample the web shows without an API is made here from synthetic signals by the same functions the API uses, so the
two cannot drift. Regenerate with: python services/api/tests/test_changeovers_routes.py --write
"""
from __future__ import annotations

import json
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from api.routes import changeovers as routes

SAMPLE = Path(__file__).resolve().parents[3] / "apps" / "web" / "features" / "changeovers" / "sample.json"
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
STEPS = [("drain", "Run the old product out", "internal", 6), ("guides", "Change guide rails", "internal", 8),
         ("labels", "Stage new label rolls", "external", 3), ("nozzles", "Swap filler nozzles", "internal", 10),
         ("verify", "First-off quality check", "internal", 5)]
STEP_DEFS = [{"id": i, "name": n, "kind": k, "target_minutes": t} for i, n, k, t in STEPS]


def sample_data() -> dict:
    """Eight weeks of one line: two product pairs, three changeovers a week, a SMED project on one pair."""
    products, counts, runs = [], [], []
    total, t = 0.0, datetime(2026, 10, 19, 6, 0, tzinfo=timezone.utc)
    done_on = date(2026, 11, 16)
    current = "500 ml"
    products.append((t, current))

    def run_line(minutes: int, rate: float) -> None:
        nonlocal total, t
        for _ in range(minutes):
            t += timedelta(minutes=1)
            total += rate
            counts.append((t, total))

    counts.append((t, total))
    for week in range(8):
        for slot, (day, to) in enumerate(((0, "1 L"), (2, "330 ml"), (3, "500 ml"))):
            when = datetime(2026, 10, 19, 7, 0, tzinfo=timezone.utc) + timedelta(weeks=week, days=day)
            if week == 7 and slot == 2:
                break
            t = when - timedelta(minutes=40)
            counts.append((t, total))
            run_line(40, 100)
            smed = current == "500 ml" and to == "1 L" and when.date() >= done_on
            step_min = [6 + (week * 2) % 4, (13 if not smed else 7) + (week % 3) * 2, 3,
                        (16 if not smed else 9) + (week * 5) % 7, 5 + week % 2]
            stopped = sum(step_min) - step_min[2]                  # the external step happens while still running
            start = t
            products.append((start + timedelta(minutes=1), to))
            tick = start
            done = []
            for (sid, *_), m in zip(STEPS, step_min):
                tick += timedelta(minutes=m)
                done.append({"step_id": sid, "at": tick, "undo": False})
            run_line(stopped, 0)
            run_line(4, 55)
            run_line(20, 96)
            runs.append({"id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"sample-{week}-{slot}")), "from_product": current,
                         "to_product": to, "started_at": start, "finished_at": tick, "planned_minutes": None,
                         "steps": STEP_DEFS, "taps": done, "crew": ("Crew A", "Crew B", "Crew C")[slot],
                         "notes": "Guide rail bolt seized" if (week, slot) == (2, 0) else ""})
            current = to
            run_line(30, 100)
    return {
        "line": {"id": "sample-line", "name": "Line 4", "plant_id": "sample-plant", "tz": "UTC", "shifts": [
            {"name": "A", "start": "06:00", "end": "14:00"}, {"name": "B", "start": "14:00", "end": "22:00"}]},
        "setting": {"connection_id": "00000000-0000-0000-0000-000000000001", "product_address": "Line4/Recipe",
                    "count_address": "Line4/GoodCount", "ideal_rate_per_min": 100.0, "target_pct": 90.0,
                    "sustain_minutes": 5.0, "ideal_by_product": {}},
        "products": products, "counts": counts, "stops": [], "runs": runs,
        "templates": [
            {"from_product": "", "to_product": "", "planned_minutes": 40.0, "steps": STEP_DEFS},
            {"from_product": "500 ml", "to_product": "1 L", "planned_minutes": 35.0, "steps": STEP_DEFS}],
        "projects": [{"id": "sample-smed", "title": "SMED: 500 ml to 1 L", "status": "done", "completed_on": done_on,
                      "from_product": "500 ml", "to_product": "1 L"}],
        "connections": [{"id": "00000000-0000-0000-0000-000000000001", "label": "Line 4 OPC UA",
                         "addresses": ["Line4/GoodCount", "Line4/Recipe"]}],
    }


def sample_json() -> str:
    data = sample_data()
    overview = routes.build_overview(data, days=90, now=NOW)
    return json.dumps(overview.model_dump(mode="json"), indent=1) + "\n"


def test_web_sample_matches_the_rules():
    assert json.loads(SAMPLE.read_text(encoding="utf-8")) == json.loads(sample_json())


def test_log_pairs_steps_and_fix_check():
    out = routes.build_overview(sample_data(), days=90, now=NOW)
    assert len(out.log) == 23 and {e.status for e in out.log} == {"done"} and {e.source for e in out.log} == {"data"}
    first = out.log[-1]
    assert (first.from_product, first.to_product, first.shift, first.crew, first.planned_minutes) == ("500 ml", "1 L", "A", "Crew A", 35)
    assert first.minutes == 44 and first.steps[0].minutes == 6          # the stop plus four minutes of ramp
    pair = next(p for p in out.pairs if (p.from_product, p.to_product) == ("500 ml", "1 L"))
    assert len(pair.most_variable) == 3 and "labels" not in pair.most_variable
    assert out.projects[0].check["state"] == "working"
    assert sum(w["count"] for w in out.weekly) == 23


def test_a_run_with_nothing_detected_stands_on_its_own():
    data = sample_data()
    data["setting"], data["products"], data["counts"] = None, [], []
    out = routes.build_overview(data, days=90, now=NOW)
    assert {e.source for e in out.log} == {"floor"} and out.log[0].minutes is not None


def test_floor_lists_only_changeovers_still_running():
    data = sample_data()
    open_ = {**data["runs"][-1], "id": "open", "started_at": NOW - timedelta(minutes=5), "finished_at": None, "taps": []}
    out = routes.build_floor(data["line"], data["templates"], [*data["runs"], open_], NOW)
    assert [r.run_id for r in out.open_runs] == ["open"] and out.products == ["1 L", "330 ml", "500 ml"]


def test_validation_and_read_only_scope():
    from v3_harness import make_client, principal

    c, who = make_client(routes.router)
    who.current = principal(scopes=frozenset({"plant:read"}))
    lid = str(uuid.uuid4())
    step = {"id": "a", "name": "A", "kind": "internal"}
    for method, url, body in (
            ("put", f"/lines/{lid}/changeovers/settings", {"ideal_rate_per_min": 10}),
            ("put", f"/lines/{lid}/changeovers/templates", {"steps": [step]}),
            ("post", f"/lines/{lid}/changeovers/projects", {"project_id": lid}),
            ("post", "/changeovers/sync", {"items": [{"client_id": "c" * 8, "op": "start", "run_id": lid, "line_id": lid,
                                                      "at": NOW.isoformat()}]})):
        assert getattr(c, method)(url, json=body).status_code == 403, url
    who.current = principal()
    assert c.put(f"/lines/{lid}/changeovers/settings", json={"ideal_rate_per_min": 0}).status_code == 422
    assert c.put(f"/lines/{lid}/changeovers/templates", json={"steps": [{**step, "kind": "other"}]}).status_code == 422
    assert c.post("/changeovers/sync", json={"items": []}).status_code == 422
    assert c.get(f"/lines/{lid}/changeovers", params={"days": 1}).status_code == 422


if __name__ == "__main__" and "--write" in sys.argv:
    SAMPLE.write_text(sample_json(), encoding="utf-8", newline="\n")
