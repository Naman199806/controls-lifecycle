"""Brief 368 end to end, on synthetic data: a plant PC reads a stopped filler, is switched off, and comes back. The
collector's real reading log and uplink against the real routes. The line's KPI page shows the time it was off as not
read, with the reason; the stop ends there and a new one starts when reading returns."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rehearsal"))

from silence import at, env, run, stops_of  # noqa: F401 - env is a fixture


def test_a_pc_that_was_off_is_shown_as_not_read(env, monkeypatch, tmp_path):
    c, *_rest, ids = env
    cid, kpis, _conns = run(env, monkeypatch, tmp_path, minutes=150, stops=[(20, 140)], power=[(40, 100)])
    report = c.get(f"/lines/{ids['line']}/kpis", params={"days": 1, "end": at(150).isoformat()}).json()
    (gap,) = report["gaps"]
    assert gap["reason"] == "not read: the plant PC was off" and report["gap_machines"] == ["Filler 3"]
    first, again = stops_of(cid, kpis)
    assert first[1] <= 40 and again[0] >= 100                 # never joined, the hours between never filled
    # the other company sees none of it
    from v3_harness import TENANT_B, USER_B, principal

    who = env[1]
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.get(f"/lines/{ids['line']}/kpis").status_code == 404
    assert c.post(f"/connections/{cid}/collector/health", json={"status": "up", "reading": []}).status_code == 404
