"""The clocks of the rehearsal (brief 366), on the SIMULATED plant: one more source whose clock is an hour behind, on a
line of its own so no number of the shift changes, and what Racklore must say about every source at the end.

PLC D is seven minutes behind (plant.BEHIND) and the extra one an hour: both are flagged. PLC A uploads late after its
dropped links and its clock is right: it is not."""
from __future__ import annotations

import asyncio
import threading
from datetime import timedelta
from typing import Any

import plant as P
import truth as T

HOUR = timedelta(hours=1)
MACHINE = P.Machine("M15", "Case erector", "Case erecter", "E")
TOLERANCE_S = 30
WRONG = ("behind", "ahead", "jumping")


class HourOff:
    def __init__(self, run: Any) -> None:
        self.run, self.plc, self.line_id, self.cid = run, None, "", ""
        self._stop = threading.Event()

    def start(self) -> None:
        """Make the line, the machine and the connection, type its address on the plant PC and turn it on."""
        run, api, plant = self.run, self.run.api, self.run.plant
        self.plc = P._opcua_server([MACHINE], HOUR)
        plant._do(self.plc.start())
        asyncio.run_coroutine_threadsafe(self._drive(), plant.loop)
        site = api.call("POST", "/plants", json={"name": "Sample Annex"})["id"]
        self.line_id = api.call("POST", f"/plants/{site}/lines", json={"name": "Sample Annex line"})["id"]
        api.call("PATCH", f"/api-keys/{run.key_id}", json={"line_ids": [run.line_id, self.line_id]})  # the plant PC reads it too
        machine = api.call("POST", f"/lines/{self.line_id}/machines", json={"name": MACHINE.name})["id"]
        self.cid = api.call("POST", "/connections", json={"line_id": self.line_id, "kind": "opcua",
                                                          "endpoint_label": "Case erector PLC"})["id"]
        code, said = run.pc.command("connection", "set", self.cid, "--set",
                                    f"endpoint=opc.tcp://127.0.0.1:{self.plc.port}/plantsim/")
        assert code == 0, f"collector connection set (hour off): {said[-800:]}"
        items = [{"address": self.plc.node_id(f"{MACHINE.tag}.State"), "machine_id": machine, "role": "run_state",
                  "params": {}},
                 {"address": self.plc.node_id(f"{MACHINE.tag}.GoodCount"), "machine_id": machine, "role": "good_count",
                  "params": {"ideal_cycle_seconds": 1}}]
        api.call("PUT", f"/connections/{self.cid}/map", json={"items": items})
        api.call("POST", f"/connections/{self.cid}/status", json={"on": True})

    async def _drive(self) -> None:
        count = 0
        while not self._stop.is_set():
            count += 1
            ts = P.now_ms() - HOUR
            for tag, value in (("State", P.RUNNING), ("GoodCount", count)):
                await self.plc.put(f"{MACHINE.tag}.{tag}", value, ts)
            await asyncio.sleep(1)

    def stop(self) -> None:
        self._stop.set()
        if self.plc is not None:
            self.run.plant._do(self.plc.stop())


def checks(api: Any, line_id: str, connections: dict[str, str], hour_off: HourOff) -> list[dict[str, Any]]:
    said = {x["connection_id"]: x for line in (line_id, hour_off.line_id)
            for x in api.call("GET", "/clocks", params={"line_id": line})["items"]}
    out: list[T.Check] = []

    def behind(name: str, cid: str, seconds: float) -> None:
        got = said.get(cid, {})
        ok = got.get("verdict") == "behind" and abs((got.get("offset_s") or 0) - seconds) <= TOLERANCE_S
        out.append(T.Check(f"{name} is flagged as behind", ok, seconds, [got.get("verdict"), got.get("offset_s")]))

    behind("the source seven minutes behind", connections[P.BEHIND[0]], P.BEHIND[1].total_seconds())
    behind("the source an hour behind", hour_off.cid, HOUR.total_seconds())
    for conn, cid in connections.items():
        if conn != P.BEHIND[0]:
            verdict = said.get(cid, {}).get("verdict")
            out.append(T.Check(f"{P.CONNECTIONS[conn][1]}, clock right, is not flagged", verdict not in WRONG,
                               "not flagged", verdict))
    return [c.to_json() for c in out]
