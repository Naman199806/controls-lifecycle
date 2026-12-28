"""E2E (brief 341): plantsim's scripted shift through the real API, then the rate the 3D view draws.

The test plant's ground truth says how fast the line makes good parts while it runs. Its counter readings are uploaded
as the collector does, and ``/lines/{id}/motion`` must give that rate within 2 percent, zero while it stands, no rate
where nothing was read, and the machines of a scripted jam in the order they started waiting.

Run: STORE_TEST_DATABASE_URL=postgresql://... pytest tests/e2e/test_line_motion.py
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from test_line_layout import _post, client, engine, pytestmark  # noqa: F401  (fixtures)

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services" / "plantsim" / "src"))

from plantsim.line import LineSpec, simulate  # noqa: E402

IDEAL = 0.6


def _iso(t: datetime) -> str:
    return t.isoformat()


def _setup(client, names):  # noqa: F811
    plant = _post(client, "/plants", name="Sample plant")
    line = _post(client, f"/plants/{plant['id']}/lines", name="Bottling line 1")
    ids = [_post(client, f"/lines/{line['id']}/machines", name=n)["id"] for n in names]
    cid = _post(client, "/connections", line_id=line["id"], kind="opcua", endpoint_label="Sample PLC")["id"]
    items = []
    for i, m in enumerate(ids):
        items.append({"address": f"m{i}.State", "machine_id": m, "role": "run_state",
                      "params": {"running": [1], "stopped": [0], "idle": [2], "faulted": [3]}})
        items.append({"address": f"m{i}.Good", "machine_id": m, "role": "good_count",
                      "params": {"ideal_cycle_seconds": IDEAL}})
        items.append({"address": f"m{i}.Fault", "machine_id": m, "role": "fault_code",
                      "params": {"reasons": {"B1": "Blocked downstream", "F12": "Jam at infeed"}}})
    r = client.put(f"/connections/{cid}/map", json={"items": items})
    assert r.status_code == 200, r.text
    r = client.post(f"/connections/{cid}/status", json={"on": True})
    assert r.status_code == 200, r.text
    return line["id"], ids, cid


def _send(client, cid, items):  # noqa: F811
    for i in range(0, len(items), 500):
        r = client.post(f"/connections/{cid}/collector/signals", json={"items": items[i:i + 500]})
        assert r.status_code == 200, r.text


def test_the_drawn_rate_is_the_test_plants_rate_within_2_percent(client):  # noqa: F811
    start = (datetime.now(timezone.utc) - timedelta(hours=3)).replace(second=20, microsecond=0)
    gt = simulate(LineSpec(seed=7, hours=2, start=start))
    line, (filler,), cid = _setup(client, ["Filler"])
    items = []
    for e in gt.events:
        if e.kind == "count":
            items.append({"address": "m0.Good", "ts": _iso(e.ts), "value": e.good})
        elif e.kind == "state":
            items.append({"address": "m0.State", "ts": _iso(e.ts), "value": e.state_code})
    _send(client, cid, items)

    r = client.get(f"/lines/{line}/motion", params={"start": _iso(gt.start), "end": _iso(gt.end)})
    assert r.status_code == 200, r.text
    (m,) = r.json()["machines"]
    assert m["id"] == filler and m["counter"] is True
    true = gt.spec.rate_per_min * (1 - gt.spec.reject_rate)          # good parts a minute while running
    steps = [(datetime.fromisoformat(s["start"].replace("Z", "+00:00")),
              datetime.fromisoformat(s["end"].replace("Z", "+00:00")), s["per_min"]) for s in m["steps"]]
    checked = 0
    for seg in gt.segments:
        for a, b, rate in steps:
            # A step wholly inside one stretch of the shift, a minute from its edges.
            if rate is None or a < seg.start or b > seg.end:
                continue
            checked += 1
            if seg.state == "running":
                assert abs(rate - true) <= 0.02 * true, (a, b, rate, true)
            else:
                assert rate == 0, (a, b, rate, seg.state)
    assert checked >= 10
    moving = [(b - a).total_seconds() for a, b, rate in steps if rate]
    assert sum(moving) >= 0.8 * gt.run_seconds(gt.end)               # and it is measured for most of the running time


def test_a_scripted_jam_gives_the_order_in_which_the_machines_waited(client):  # noqa: F811
    # inside one hour, so never over a change of shift: the replay shows the shift that holds `start`
    start = (datetime.now(timezone.utc) - timedelta(hours=1)).replace(minute=5, second=0, microsecond=0)
    line, ids, cid = _setup(client, ["Filler", "Capper", "Labeller"])
    at = lambda s: _iso(start + timedelta(seconds=s))  # noqa: E731
    # The labeller jams at 10 min; the capper waits 40 s later, the filler 90 s later.
    items = []
    for i, (state, code, waits_from) in enumerate([(2, "B1", 690), (2, "B1", 640), (3, "F12", 600)]):
        items += [{"address": f"m{i}.State", "ts": at(0), "value": 1},
                  {"address": f"m{i}.Fault", "ts": at(waits_from - 1), "value": code},
                  {"address": f"m{i}.State", "ts": at(waits_from), "value": state},
                  {"address": f"m{i}.State", "ts": at(1200), "value": 1}]
    _send(client, cid, items)

    r = client.get(f"/lines/{line}/replay", params={"start": at(0)})
    assert r.status_code == 200, r.text
    stops = {m["id"]: m["stops"] for m in r.json()["machines"]}
    order = sorted(ids, key=lambda i: stops[i][0]["started_at"])
    assert order == [ids[2], ids[1], ids[0]]
    assert [stops[i][0]["reason_text"] for i in order] == ["Jam at infeed", "Blocked downstream", "Blocked downstream"]
