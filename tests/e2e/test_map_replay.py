"""E2E (brief 313): replay the sample plant's 28 days from zero.

The sample MES exports (``scripts/sample_plant/make_files.py``) are imported, then every shift of the 28 days is read
back with GET /lines/{id}/replay. Each machine's unplanned stop time across the replayed shifts must equal what the
downtime file holds, and the same data must answer the PM and data-health overlays' reads.

Run: STORE_TEST_DATABASE_URL=postgresql://... pytest tests/e2e/test_map_replay.py
"""
from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone

from test_line_layout import ROOT, _post, client, engine, pytestmark, sample  # noqa: F401  (fixtures)

import make_files  # noqa: E402  (test_line_layout put scripts/sample_plant on the path)


def _when(raw: str) -> datetime:
    return datetime.fromisoformat(raw.replace("Z", "+00:00"))


def _union_minutes(spans: list[tuple[datetime, datetime]]) -> float:
    total, end = 0.0, None
    for a, b in sorted(spans):
        a = a if end is None else max(a, end)
        if b > a:
            total += (b - a).total_seconds() / 60
        end = b if end is None else max(end, b)
    return total


def test_every_shift_of_the_sample_month_replays(client, tmp_path):  # noqa: F811
    assert ROOT.exists()
    make_files.make(tmp_path)
    plant = _post(client, "/plants", name="Sample plant")
    line = _post(client, f"/plants/{plant['id']}/lines", name=make_files.LINE)
    for name in make_files.MACHINES.values():
        _post(client, f"/lines/{line['id']}/machines", name=name)
    for name, kind in (("MES_L3_production_Nov2026.csv", "production"), ("MES_L3_downtime_Nov2026.csv", "downtime")):
        r = client.post("/kpis/import", files={"file": (name, (tmp_path / name).read_bytes())}, data={"kind": kind})
        assert r.status_code == 200, r.text

    with (tmp_path / "MES_L3_downtime_Nov2026.csv").open(encoding="utf-8", newline="") as f:
        rows = [r for r in csv.DictReader(f) if r["Category"] == "Unplanned"]
    utc = lambda v: datetime.strptime(v, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)  # noqa: E731
    expected = {m: _union_minutes([(utc(r["Start Time"]), utc(r["End Time"])) for r in rows if r["Machine"] == m])
                for m in make_files.MACHINES.values()}

    url = f"/lines/{line['id']}/replay"
    first = make_files.START.replace(tzinfo=timezone.utc)
    got: dict[str, list[tuple[datetime, datetime]]] = {m: [] for m in expected}
    shifts_with_records = 0
    for n in range(make_files.DAYS * 3):
        start = first + timedelta(hours=8 * n)
        d = client.get(url, params={"start": start.isoformat()}).json()
        assert _when(d["shift"]["start"]) == start, d
        assert d["unassigned_stops"] == 0 and len(d["machines"]) == len(expected)
        a, b = start, _when(d["shift"]["end"])
        shifts_with_records += all(m["seen"] for m in d["machines"])
        for m in d["machines"]:
            got[m["name"]] += [(max(a, _when(s["started_at"])), min(b, _when(s["ended_at"])))
                               for s in m["stops"] if not s["planned"]]
    assert shifts_with_records == make_files.DAYS * 3
    assert {m: _union_minutes(v) for m, v in got.items()} == expected
    assert sum(expected.values()) > 0

    newest = client.get(url).json()
    assert newest["shift"] == newest["shifts"][0] and len(newest["shifts"]) >= 3 * make_files.DAYS - 3
    assert client.get(f"/lines/{line['id']}/pm/tasks", params={"status": "active"}).status_code == 200
    assert client.get(f"/lines/{line['id']}/data-quality").status_code == 200
