"""``python -m worker.move_values`` (brief 381): the options reach the move and the result is printed."""
from __future__ import annotations

import json

from store import live_values_move
from worker import jobs, move_values


def test_options_reach_the_move(monkeypatch, capsys):
    seen = {}

    def fake(engine, **kw):
        seen.update(kw, engine=engine)
        return {"moved_values": 3, "connections_left": 0}

    monkeypatch.setattr(jobs, "_store_engine", lambda: "engine")
    monkeypatch.setattr(live_values_move, "move_values", fake)
    assert move_values.main(["--batch", "100", "--minutes", "2", "--pause", "0.5"]) == 0
    assert seen == {"engine": "engine", "batch": 100, "max_seconds": 120.0, "pause": 0.5}
    assert json.loads(capsys.readouterr().out) == {"moved_values": 3, "connections_left": 0}
