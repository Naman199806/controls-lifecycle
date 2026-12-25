"""python -m collector.sources.historian {tags,backfill} --config historian.toml

    tags      list the historian's tags and the role mapping suggested from their names (add --write-map to save a draft
              signal map for the mapping review: it only names addresses to READ)
    backfill  pull --from .. --to .. (UTC dates) for the mapped tags into the edge buffer and send them to the API

    api_url = "https://api.example.com"
    api_key_env = "COLLECTOR_API_KEY"          # an ingest:write key; the value is read from this host's environment
    connection_id = "<uuid from the wizard>"
    state_dir = "C:/ProgramData/ControlsCollector/historian"
    signal_map_file = "signal-map.toml"        # optional: otherwise the map confirmed in the wizard is fetched

    [source]                                   # kind = pi | canary | influx | ignition (see build.py)
    kind = "pi"
    base_url = "https://pi.plant.local/piwebapi"
    username = "racklore-readonly"
    password_env = "PI_PASSWORD"

    [backfill]
    page_size = 1000
    requests_per_second = 5
    window_days = 1
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import tomllib
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

from collector import __version__, tls
from collector.errors import CollectorConfigError, CollectorError
from collector.mapping.buffer import SignalBuffer
from collector.mapping.signal_map import load_signal_map, save_signal_map
from collector.mapping.uplink import Uplink
from collector.sources.historian.backfill import Backfill
from collector.sources.historian.build import build_history
from collector.sources.historian.mapping import suggest_historian_mappings

TOP = {"api_url", "api_key_env", "connection_id", "state_dir", "signal_map_file", "source", "backfill"}
BACKFILL_KEYS = {"page_size", "requests_per_second", "window_days"}
ROLE_FOR = ("run_state", "good_count", "fault_code")


def _load(path: str) -> tuple[dict[str, Any], Path]:
    p = Path(path)
    try:
        doc = tomllib.loads(p.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise CollectorConfigError(f"cannot read {p}: {e}") from e
    unknown = sorted(set(doc) - TOP)
    if unknown:
        raise CollectorConfigError(f"unknown keys: {', '.join(unknown)}")
    if not isinstance(doc.get("source"), dict):
        raise CollectorConfigError("the config needs a [source] table")
    return doc, p.parent


def _day(text: str) -> datetime:
    try:
        return datetime.combine(date.fromisoformat(text), time.min, tzinfo=timezone.utc)
    except ValueError as e:
        raise SystemExit(f"{text!r} is not a date (YYYY-MM-DD)") from e


def _http(doc: dict[str, Any]) -> httpx.Client:
    name = str(doc.get("api_key_env") or "COLLECTOR_API_KEY")
    key = os.environ.get(name)
    if not key:
        raise SystemExit(f"environment variable {name} (the collector API key) is not set")
    return httpx.Client(base_url=str(doc["api_url"]).rstrip("/"), timeout=30.0, verify=tls.context(),
                        headers={"X-API-Key": key, "User-Agent": f"collector/{__version__}"})


def cmd_tags(doc: dict[str, Any], base: Path, write_map: str | None) -> int:
    reader = build_history(doc["source"])
    try:
        tags = reader.tags()
    finally:
        reader.close()
    s = suggest_historian_mappings(tags)
    print(f"{len(tags)} tags")
    items = []
    for m in s.machines:
        print(f"\n{m.machine}")
        for role, cands in m.roles.items():
            c = cands[0]
            print(f"  {role}: {c.tag}  (score {c.score}; {c.why()})")
            items.append({"address": c.address, "machine_name": m.machine, "role": role,
                          **({"polarity": c.polarity} if c.polarity else {})})
    for w in s.warnings:
        print(f"warning: {w}")
    if write_map:
        n = save_signal_map(write_map, items)
        print(f"\nsaved a draft signal map with {n} signals to {write_map}: review it before use")
    return 0


def cmd_backfill(doc: dict[str, Any], base: Path, start: datetime, end: datetime) -> int:
    for k in ("api_url", "connection_id"):
        if not doc.get(k):
            raise CollectorConfigError(f"the config needs {k}")
    extra = sorted(set(doc.get("backfill", {})) - BACKFILL_KEYS)
    if extra:
        raise CollectorConfigError(f"unknown keys in [backfill]: {', '.join(extra)}")
    opts = doc.get("backfill", {})
    state = Path(str(doc.get("state_dir") or "state"))
    state = state if state.is_absolute() else base / state
    cid = str(doc["connection_id"])
    http = _http(doc)
    uplink = Uplink(http, cid)
    smf = doc.get("signal_map_file")
    smap = load_signal_map(base / str(smf)) if smf else uplink.fetch_map()
    addresses = smap.addresses
    if not addresses:
        raise CollectorConfigError("the signal map is empty: confirm a map in the wizard (or set signal_map_file) first")
    reader = build_history(doc["source"])
    buf = SignalBuffer(state / f"historian-{cid}.sqlite")

    def drain() -> None:
        while buf.count():
            r = uplink.flush(buf)
            if r.error:
                raise SystemExit(f"upload failed: {r.error}")
            if r.skipped:                                   # backing off after a failure: wait, do not spin
                time.sleep(1.0)

    try:
        bf = Backfill(reader, buf, state / f"backfill-{cid}.json", connection_id=cid, drain=drain,
                      page_size=int(opts.get("page_size", 1000)), requests_per_second=float(opts.get("requests_per_second", 5)),
                      window=timedelta(days=float(opts.get("window_days", 1))))
        res = bf.run(addresses, start, end)
        drain()
    finally:
        buf.close()
        reader.close()
        http.close()
    print(f"{res.status}: {res.added} values added from {res.read} read in {res.pages} requests; "
          f"{res.skipped_bad} bad-quality skipped; {res.tags_done}/{res.tags_total} tags done"
          + (f"; {res.error}" if res.error else ""))
    return 0 if res.status == "done" else 3


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m collector.sources.historian")
    p.add_argument("command", choices=["tags", "backfill"])
    p.add_argument("--config", required=True)
    p.add_argument("--write-map", help="tags: save the suggested roles as a draft signal map here")
    p.add_argument("--from", dest="start", help="backfill: first day, YYYY-MM-DD (UTC)")
    p.add_argument("--to", dest="end", help="backfill: last day, YYYY-MM-DD (UTC, included)")
    a = p.parse_args(argv)
    try:
        doc, base = _load(a.config)
        if a.command == "tags":
            return cmd_tags(doc, base, a.write_map)
        if not (a.start and a.end):
            p.error("backfill needs --from and --to")
        return cmd_backfill(doc, base, _day(a.start), _day(a.end) + timedelta(days=1))
    except CollectorError as e:
        print(f"{e.code}: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
