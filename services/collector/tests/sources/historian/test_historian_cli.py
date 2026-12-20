"""`python -m collector.sources.historian`: list tags with suggestions, save a draft map, and backfill through the uplink."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

import collector.sources.historian.__main__ as cli
from collector.mapping.signal_map import load_signal_map
from collector.sources.base import Value
from collector.sources.historian import HistorianTag, HistoryReader

UTC = timezone.utc
D0 = datetime(2026, 3, 1, tzinfo=UTC)


class Fake(HistoryReader):
    kind = "fake"

    def __init__(self):
        self.closed = False
        self.data = {"addr:Filler.GoodCount": [Value("addr:Filler.GoodCount", i, D0 + timedelta(minutes=i)) for i in range(0, 3 * 1440, 10)]}

    def tags(self):
        return [HistorianTag("addr:Filler.Running", "Filler.Running", "Machine running", None, "Digital"),
                HistorianTag("addr:Filler.GoodCount", "Filler.GoodCount", "Good parts", "parts", "Int32")]

    def read_page(self, address, start, end, limit):
        return [v for v in self.data.get(address, []) if start <= v.ts < end][:limit]

    def close(self):
        self.closed = True


@pytest.fixture()
def config(tmp_path, monkeypatch):
    sm = tmp_path / "map.toml"
    sm.write_text('[[signal]]\naddress = "addr:Filler.GoodCount"\nrole = "good_count"\n', encoding="utf-8")
    cfg = tmp_path / "h.toml"
    cfg.write_text(f'api_url = "https://api.test"\nconnection_id = "c1"\nstate_dir = "state"\nsignal_map_file = "map.toml"\n'
                   f'[source]\nkind = "pi"\nbase_url = "https://pi.test"\n[backfill]\npage_size = 100\nwindow_days = 1\n', encoding="utf-8")
    reader = Fake()
    monkeypatch.setattr(cli, "build_history", lambda source: reader)
    monkeypatch.setenv("COLLECTOR_API_KEY", "k")
    return cfg, reader, tmp_path


def test_tags_prints_suggestions_and_saves_a_draft_map(config, capsys, tmp_path):
    cfg, _r, _ = config
    out = tmp_path / "draft.toml"
    assert cli.main(["tags", "--config", str(cfg), "--write-map", str(out)]) == 0
    text = capsys.readouterr().out
    assert "2 tags" in text and "good_count: Filler.GoodCount" in text and "run_state: Filler.Running" in text
    saved = {i["address"]: i["role"] for i in load_signal_map(out).items}
    assert saved == {"addr:Filler.Running": "run_state", "addr:Filler.GoodCount": "good_count"}


def test_backfill_sends_the_range_in_late_batches_and_reads_nothing_else(config, monkeypatch, capsys):
    cfg, reader, tmp = config
    posts: list[dict] = []

    def handler(r: httpx.Request):
        assert r.method == "POST" and r.url.path == "/connections/c1/collector/signals" and r.headers["x-api-key"] == "k"
        posts.append(json.loads(r.content))
        return httpx.Response(200, json={"received": 1, "accepted": 1})
    monkeypatch.setattr(cli, "_http", lambda doc: httpx.Client(base_url="https://api.test", transport=httpx.MockTransport(handler),
                                                              headers={"X-API-Key": "k"}))
    assert cli.main(["backfill", "--config", str(cfg), "--from", "2026-03-01", "--to", "2026-03-03"]) == 0
    sent = [i for b in posts for i in b["items"]]
    assert len(sent) == 3 * 144 and all(b["late"] for b in posts)             # 3 days at one value per 10 minutes
    assert sent[0]["ts"] < sent[-1]["ts"] and {i["address"] for i in sent} == {"addr:Filler.GoodCount"}
    assert reader.closed and "done" in capsys.readouterr().out


@pytest.mark.parametrize("extra, msg", [('bogus = 1\n', "unknown keys"), ('[backfill]\nspeed = 9\n', "unknown keys in")])
def test_unknown_config_keys_are_refused(tmp_path, extra, msg, capsys):
    p = tmp_path / "bad.toml"
    base = 'api_url = "https://a"\nconnection_id = "c"\n'
    p.write_text((extra + base if extra.startswith("bogus") else base) + '[source]\nkind = "pi"\nbase_url = "https://p"\n'
                 + (extra if not extra.startswith("bogus") else ""), encoding="utf-8")
    assert cli.main(["backfill", "--config", str(p), "--from", "2026-03-01", "--to", "2026-03-02"]) == 2
    assert msg in capsys.readouterr().err
