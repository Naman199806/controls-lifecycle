"""Brief 301 routes: three SAMPLE plants, who sees what, like-for-like marks, CSV and PDF. The database is faked; the rules are real."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from v3_harness import make_client, principal

from api.routes import portfolio as routes
from store import portfolio as st

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
AK, DA, TO = ("00000000-0000-0000-0000-00000000000%d" % i for i in (1, 2, 3))
PLANTS = [(AK, "Akron"), (DA, "Dayton"), (TO, "Toledo")]


def parts(planned, run, ideal, good, total):
    return {"planned_production_minutes": planned, "run_minutes": run, "ideal_minutes": ideal, "good_count": good,
            "total_count": total}


GOOD, MID, LOW = (parts(1000, 900, 810, 790, 800), parts(1000, 700, 490, 480, 490),
                  parts(1000, 600, 360, 350, 360))


def line(lid, plant, name, p, *, definition=None, last=NOW - timedelta(hours=3), trust=(), critical=0, top=("Minor stops", 90.0)):
    names = dict(PLANTS)
    value = st._parts_oee([p])
    return st.LineIn(line_id=lid, line_name=name, plant_id=plant, plant_name=names[plant], sample=True, has_data=True,
                     trust_reasons=trust, oee=value, weeks=(value,) * 13, week_parts=(p,) * 13, top_loss=top,
                     critical_open=critical, last_data_at=last, definition_id=definition)


LINES = [
    line("a1", AK, "Filler line 1", GOOD, critical=1),
    line("a2", AK, "Packaging line 2", MID),
    line("d1", DA, "Extruder 1", LOW),
    line("d2", DA, "Extruder 2", GOOD, definition="kpi-library-old"),
    line("t1", TO, "Blow moulder", GOOD, last=NOW - timedelta(days=6)),
]


class Fake:
    def __init__(self, **who):
        self.who = {"is_admin": False, "is_operations": False, "role": None, "team_plants": set(), "plants": PLANTS, **who}
        self.asked: list[list[str]] = []

    def access(self, principal):
        return self.who

    def lines(self, principal, plant_ids, now, weeks):
        self.asked.append(list(plant_ids))
        return [x for x in LINES if x.plant_id in plant_ids], False, "2026-W50"


@pytest.fixture
def get(monkeypatch):
    def _get(path, **who):
        fake = Fake(**who)
        monkeypatch.setattr(routes, "_source", lambda: fake)
        monkeypatch.setattr(routes, "_now", lambda: NOW)
        client, current = make_client(routes.router)
        current.current = principal()
        res = client.get(path)
        res.fake = fake
        return res
    return _get


def test_operations_sees_three_plants_ranked_like_for_like_and_the_rest_marked(get):
    res = get("/portfolio", is_operations=True)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["scope"] == "company" and body["weeks"] == 13 and body["sample"] is True
    assert [p["plant_name"] for p in body["plants"]] == ["Akron", "Dayton", "Toledo"]
    by = {x["line_name"]: x for x in body["lines"]}
    assert by["Filler line 1"]["rank"] == 1 and by["Packaging line 2"]["rank"] == 2 and by["Extruder 1"]["rank"] == 3
    assert by["Extruder 2"]["rank"] is None and by["Extruder 2"]["marks"][0]["kind"] == "definition"
    assert by["Blow moulder"]["rank"] is None and by["Blow moulder"]["marks"][0]["kind"] == "stale"
    assert by["Filler line 1"]["critical_open"] == 1 and by["Filler line 1"]["top_loss"]["label"] == "Minor stops"
    assert len(by["Filler line 1"]["trend"]) == 13
    plants = {p["plant_name"]: p for p in body["plants"]}
    assert plants["Toledo"]["rank"] is None and plants["Toledo"]["marks"][0]["kind"] == "no_comparable"
    assert plants["Akron"]["rank"] == 1 and plants["Dayton"]["rank"] == 2


def test_weeks_4_gives_a_four_week_trend_and_other_windows_are_refused(get):
    body = get("/portfolio?weeks=4", is_operations=True).json()
    assert all(len(x["trend"]) == 4 for x in body["lines"]) and len(body["plants"][0]["trend"]) == 4
    assert get("/portfolio?weeks=7", is_operations=True).status_code == 422


def test_a_plant_manager_sees_only_their_plant_and_cannot_ask_for_another(get):
    me = {"role": "manager", "team_plants": {AK}}
    res = get("/portfolio", **me)
    body = res.json()
    assert res.fake.asked == [[AK]] and body["scope"] == "plants"
    assert [p["plant_name"] for p in body["plants"]] == ["Akron"] and {x["plant_name"] for x in body["lines"]} == {"Akron"}
    assert get(f"/portfolio?plant={DA}", **me).status_code == 403
    assert get(f"/portfolio?plant={AK}", **me).status_code == 200
    assert get("/portfolio?plant=00000000-0000-0000-0000-0000000000ff", **me).status_code == 404
    for path in ("/portfolio/export.csv", "/portfolio/export.pdf"):
        assert get(f"{path}?plant={DA}", **me).status_code == 403


def test_other_roles_are_refused_everywhere(get):
    for path in ("/portfolio", "/portfolio/export.csv", "/portfolio/export.pdf"):
        assert get(path, role="maintenance", team_plants={AK}).status_code == 403
        assert get(path, role="manager", team_plants=set()).status_code == 403


def test_the_plant_filter_narrows_the_view(get):
    res = get(f"/portfolio?plant={DA}", is_operations=True)
    assert res.fake.asked == [[DA]] and {x["plant_name"] for x in res.json()["lines"]} == {"Dayton"}


def test_a_plant_with_no_lines_is_still_listed(get):
    body = get("/portfolio", is_admin=True, plants=PLANTS + [("00000000-0000-0000-0000-000000000009", "Empty")]).json()
    empty = next(p for p in body["plants"] if p["plant_name"] == "Empty")
    assert empty["lines"] == 0 and empty["marks"][0]["reason"] == "No lines yet"


def test_csv_has_one_row_per_line_with_why_not_compared_and_labels_sample_data(get):
    res = get("/portfolio/export.csv?weeks=4", is_operations=True)
    assert res.status_code == 200 and res.headers["content-type"].startswith("text/csv")
    assert "portfolio-4-weeks.csv" in res.headers["content-disposition"]
    rows = [r for r in res.text.split("\r\n") if r]
    assert len(rows) == 1 + len(LINES)
    assert rows[0].startswith('"Plant","Line","Rank"') and "Change over 4 weeks" in rows[0]
    row = next(r for r in rows if "Extruder 2" in r)
    assert '"no"' in row and "Different KPI definition" in row and row.endswith('"yes"')


def test_pdf_is_one_page(get):
    res = get("/portfolio/export.pdf", is_operations=True)
    assert res.status_code == 200 and res.headers["content-type"] == "application/pdf"
    assert res.content.startswith(b"%PDF") and res.content.count(b"/Type /Page\n") + res.content.count(b"/Type /Page ") == 1


def test_a_crowded_view_still_fits_one_page():
    many = [line(f"l{i}", AK, f"Line {i}", GOOD, critical=i % 3) for i in range(120)]
    fake = Fake(is_admin=True)
    fake.lines = lambda *a: (many, False, "2026-W50")
    view = routes.build(fake, principal(), weeks=13, plant=None, now=NOW)
    pdf = routes.to_pdf(view)
    assert pdf.count(b"/Type /Page\n") + pdf.count(b"/Type /Page ") == 1


def test_the_definition_id_is_stable_and_names_the_library():
    assert routes.definition_id() == routes.definition_id() and routes.definition_id().startswith("kpi-library-")
