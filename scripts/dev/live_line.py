"""A sample line streaming live data into the dev stack: plantsim's OPC UA server plus the real collector connection.

    python scripts/dev/live_line.py --api http://127.0.0.1:8000 --connection <id> --state-dir .dev/collector

SIMULATED. Nothing here talks to a plant. The chain is the production one:
    plantsim OpcuaPlc (read-only variables)  ->  collector.mapping.run_connection  ->  the API (X-API-Key)
The API key comes from the COLLECTOR_API_KEY environment variable (never an argument, never printed).
The line runs 100 parts a minute, jams for ~15 s about once a minute and starts again, so stops show up in minutes.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import random
import sys
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_PORT = 4851
IDEAL_CYCLE_S = 0.6        # 100 parts a minute
STATE_RUNNING, STATE_FAULTED = 1, 3

TAGS = (("State", "run_state", {"running": [1], "stopped": [0], "idle": [2], "faulted": [3]}),
        ("FaultCode", "fault_code", {"reasons": {"F12": "Jam at infeed", "F07": "Low air pressure"}}),
        ("GoodCount", "good_count", {"ideal_cycle_seconds": IDEAL_CYCLE_S}),
        ("RejectCount", "reject_count", {}),
        ("Speed", "speed", {}))


def map_items(machine_id: str, plc) -> list[dict]:
    """The signal map for the confirmed connection: what to READ, per tag (a role, never a write)."""
    return [{"address": plc.node_id(tag), "machine_id": machine_id, "role": role, "params": params}
            for tag, role, params in TAGS]


async def drive(plc, stop: asyncio.Event, seed: int = 1) -> None:
    """The PLC's own program: count parts, now and then jam. Values carry the source timestamp, like a real PLC."""
    rng = random.Random(seed)
    good = reject = 0
    jam_until = 0.0
    code = "F12"
    next_jam = 20.0
    t = 0.0
    while not stop.is_set():
        now = datetime.now(timezone.utc)
        faulted = t < jam_until
        if not faulted and t >= next_jam:
            jam_until, next_jam = t + rng.uniform(10, 20), t + rng.uniform(50, 80)
            code = rng.choice(("F12", "F12", "F07"))
            faulted = True
        if faulted:
            await plc.put("State", STATE_FAULTED, now)
            await plc.put("FaultCode", code, now)
            await plc.put("Speed", 0.0, now)
        else:
            await plc.put("FaultCode", "", now)
            await plc.put("State", STATE_RUNNING, now)
            await plc.put("Speed", 100.0 + rng.uniform(-3, 3), now)
            parts = 2
            for _ in range(parts):
                if rng.random() < 0.02:
                    reject += 1
                else:
                    good += 1
            await plc.put("GoodCount", good, now)
            await plc.put("RejectCount", reject, now)
        t += 1.0
        try:
            await asyncio.wait_for(stop.wait(), timeout=1.0)
        except asyncio.TimeoutError:
            pass


async def main_async(args) -> int:
    import httpx
    from collector.mapping import ConnectionConfig, run_connection
    from collector.sources import OpcuaSource
    from plantsim.servers.opcua import OpcuaPlc

    key = os.environ.get("COLLECTOR_API_KEY")
    if not key:
        print("COLLECTOR_API_KEY is not set", file=sys.stderr)
        return 2
    plc = OpcuaPlc(port=args.port)
    now = datetime.now(timezone.utc)
    for tag, value in (("State", STATE_RUNNING), ("FaultCode", ""), ("GoodCount", 0), ("RejectCount", 0), ("Speed", 100.0)):
        plc.values[tag] = (value, now, True)
    await plc.start()
    stop = asyncio.Event()
    state_dir = Path(args.state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    cfg = ConnectionConfig(api_url=args.api, api_key_env="COLLECTOR_API_KEY", connection_id=args.connection, kind="opcua",
                           source={}, state_dir=state_dir, flush_interval_s=2.0, health_interval_s=5.0,
                           map_refresh_s=5.0, reconnect_max_s=10.0, buffer_max_rows=100_000, period_ms=500)
    http = httpx.Client(base_url=args.api, headers={"X-API-Key": key}, timeout=30.0)
    print(f"sample line (SIMULATED) serving {plc.endpoint}", flush=True)
    try:
        await asyncio.gather(drive(plc, stop),
                             run_connection(cfg, source=OpcuaSource(plc.endpoint), http=http, stop=stop))
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        stop.set()
        http.close()
        await plc.stop()
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--api", required=True)
    ap.add_argument("--connection", required=True)
    ap.add_argument("--state-dir", default=".dev/collector")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = ap.parse_args(argv)
    try:
        return asyncio.run(main_async(args))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
