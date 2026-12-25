"""The plant PC in the drills: the real collector (``run_connection``) and the real heartbeat, with production intervals.

``collector.mapping`` accepts https only, so this builds the same config in code for the drill network's plain http. The
installed service does not start the heartbeat (brief 291 ships it as its own process), so it is started here too.
Reads ``$CTL/edge.json`` (written by the runner). Read-only toward the simulated PLC.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import threading
from pathlib import Path

import httpx

from collector.heartbeat import Heartbeat
from collector.mapping.config import ConnectionConfig
from collector.mapping.runner import run_connection
from collector.sources import OpcuaSource

import dump

SITE = "Chaos plant / Line 1"


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("asyncua").setLevel(logging.WARNING)
    ctl, state = Path(os.environ.get("CTL", "/ctl")), Path(os.environ.get("STATE_DIR", "/state"))
    c = json.loads((ctl / "edge.json").read_text(encoding="utf-8"))
    cfg = ConnectionConfig(api_url=c["api_url"], api_key_env="", connection_id=c["connection_id"], kind="opcua",
                           source={}, state_dir=state, period_ms=100)
    headers = {"X-API-Key": c["api_key"]}
    http = httpx.Client(base_url=cfg.api_url, headers=headers, timeout=30.0)
    stop = asyncio.Event()
    beat_stop = threading.Event()
    beats = Heartbeat.from_config(cfg, httpx.Client(base_url=cfg.api_url, headers=headers, timeout=10.0), site=SITE)
    threading.Thread(target=beats.run, args=(beat_stop,), daemon=True).start()
    try:
        asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, stop.set)
    except NotImplementedError:   # Windows
        pass
    try:
        stats: dict = {}
        dump.install(ctl / "diag.txt", stats)
        await run_connection(cfg, source=OpcuaSource(c["opcua"], **c.get("source", {})), http=http, stop=stop, stats_out=stats)
    finally:
        beat_stop.set()


if __name__ == "__main__":
    asyncio.run(main())
