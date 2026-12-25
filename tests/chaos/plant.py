"""The simulated PLC for the drills: plantsim's OPC UA server publishing a counter, and the truth file to count against.

Every reading is a new GoodCount value with its own source time, written to ``$CTL/truth.jsonl`` BEFORE it is published.
``PLANT_HISTORY=1`` makes the server keep history and answer HistoryRead. ``$CTL/rate`` (readings per second, default 5; 0 = stop) is how the runner ends the shift. SIMULATED: no real equipment.
"""
from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from plantsim.servers.opcua import OpcuaPlc

DEFAULT_RATE = 5.0


def rate(ctl: Path) -> float:
    try:
        return float((ctl / "rate").read_text())
    except (OSError, ValueError):
        return DEFAULT_RATE


async def main() -> None:
    ctl = Path(os.environ.get("CTL", "/ctl"))
    port = int(os.environ.get("PLANT_PORT", "4840"))
    plc = OpcuaPlc(port=port, history=os.environ.get("PLANT_HISTORY") == "1")
    plc.endpoint = f"opc.tcp://{os.environ.get('PLANT_BIND', '0.0.0.0')}:{port}/plantsim/"
    await plc.put("State", 1, datetime.now(timezone.utc))
    await plc.start()
    k = 0
    with open(ctl / "truth.jsonl", "a", encoding="utf-8") as truth:
        while True:
            per_s = rate(ctl)
            if per_s <= 0:
                await asyncio.sleep(0.2)
                continue
            k += 1
            now = datetime.now(timezone.utc)
            truth.write(json.dumps({"k": k, "ts": now.isoformat()}) + "\n")
            truth.flush()
            await plc.put("GoodCount", k, now)
            await asyncio.sleep(1 / per_s)


if __name__ == "__main__":
    asyncio.run(main())
