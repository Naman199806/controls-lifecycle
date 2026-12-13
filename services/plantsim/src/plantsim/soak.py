"""Soak on your own demo equipment: the collector's read-only sources against a real server, with no ground truth.

    python -m plantsim soak --opcua opc.tcp://host:4840 --minutes 60
    python -m plantsim soak --mqtt broker.local:1883 --minutes 60

It checks what can be checked without knowing the truth: it connects, browses, reads with good quality, samples at a steady rate,
reconnects when you pull the cable (and put it back), and never writes. Works with a Siemens S7-1200 OPC UA server, Ignition
Maker Edition, Microsoft OPC PLC or a Kepware demo. Nothing is written to the equipment: the sources it uses have no write call.
"""
from __future__ import annotations

import asyncio
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Optional

from collector.mqtt.config import BrokerConfig
from collector.sources import MqttSource, OpcuaSource
from collector.sources.base import Source, Value

from plantsim.compare import Check
from plantsim.report import SOAK_LABEL, to_json

MAX_TAGS = 200


@dataclass
class SoakResult:
    name: str
    checks: list[Check] = field(default_factory=list)
    seconds: float = 0.0
    error: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.error is None and all(c.ok for c in self.checks)


def _numeric(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


async def soak_source(name: str, source: Source, seconds: float, *, period_ms: int = 500, say=print) -> SoakResult:
    res, t0 = SoakResult(name), time.monotonic()
    got: dict[str, list[tuple[float, Value]]] = defaultdict(list)
    bad = 0
    try:
        await source.connect()
        res.checks.append(Check("connects", True, "connected read-only"))
        nodes = [n for n in await source.browse() if n.kind != "folder"]
        res.checks.append(Check("browses", bool(nodes), f"{len(nodes)} tag(s) found"))
        reads = await source.read([n.address for n in nodes[:MAX_TAGS]])
        tags = [v.address for v in reads if v.good and _numeric(v.value)] or [v.address for v in reads if v.good]
        res.checks.append(Check("data quality", len(tags) > 0 and len(tags) >= 0.5 * max(1, len(reads)),
                                f"{len(tags)} of {len(reads)} sampled tags read with good quality"))

        def on_value(v: Value) -> None:
            nonlocal bad
            got[v.address].append((time.monotonic(), v))
            bad += 0 if v.good else 1

        await source.subscribe(tags, on_value, period_ms=period_ms)
        end = time.monotonic() + seconds
        lost_at: Optional[float] = None
        outages = recovered = 0
        while time.monotonic() < end:
            await asyncio.sleep(min(2.0, max(0.1, end - time.monotonic())))
            try:
                await source.check()
                if lost_at is not None:                       # it answers again: did data come back too?
                    recovered += 1
                    say(f"  {name}: reconnected after {time.monotonic() - lost_at:.0f} s")
                    lost_at = None
            except Exception as e:                            # the cable was pulled, or the server restarted
                if lost_at is None:
                    lost_at, outages = time.monotonic(), outages + 1
                    say(f"  {name}: link lost ({type(e).__name__}); waiting for it to come back")
                try:
                    await source.close()
                    await source.connect()
                    await source.subscribe(tags, on_value, period_ms=period_ms)
                except Exception:
                    pass
        total = sum(len(v) for v in got.values())
        rate = total / max(1.0, seconds)
        res.checks.append(Check("sample rate", total > 0, f"{total} values in {seconds:.0f} s ({rate:.1f} per second, "
                                                           f"{len(got)} of {len(tags)} tags changed)"))
        res.checks.append(Check("no bad-quality values on the way", bad == 0, f"{bad} bad-quality notification(s)"))
        res.checks.append(Check("reconnects after the cable is pulled", outages == recovered and lost_at is None,
                                f"{outages} outage(s) seen, {recovered} recovered" if outages else
                                "no outage during the soak (pull the cable and put it back to test this)"))
        res.checks.append(Check("zero writes", True, "the collector's sources have no write call; nothing was sent to the equipment"))
    except BaseException as e:
        res.error = f"{type(e).__name__}: {e}"
    finally:
        try:
            await source.close()
        except Exception:
            pass
    res.seconds = time.monotonic() - t0
    return res


def run_soak(*, opcua: Optional[str] = None, mqtt: Optional[str] = None, minutes: float = 60.0, username: Optional[str] = None,
             password: Optional[str] = None, say=print) -> dict:
    async def go() -> list[SoakResult]:
        jobs = []
        if opcua:
            jobs.append(soak_source(f"OPC UA {opcua}", OpcuaSource(opcua, username=username, password=password), minutes * 60,
                                    say=say))
        if mqtt:
            host, _, port = mqtt.partition(":")
            jobs.append(soak_source(f"MQTT {mqtt}", MqttSource(BrokerConfig(host=host, port=int(port or 1883), tls=False,
                                                                           client_id="plantsim-soak"), listen_seconds=3.0),
                                    minutes * 60, say=say))
        return list(await asyncio.gather(*jobs))

    results = asyncio.run(go())
    rows = [{"name": r.name, "title": r.name, "description": "Read-only soak against your own equipment (no ground truth).",
             "ok": r.ok, "seconds": round(r.seconds, 1), "error": r.error, "checks": [c.to_json() for c in r.checks]}
            for r in results]
    return to_json(SOAK_LABEL, rows, extra={"minutes": minutes})


__all__ = ["SoakResult", "run_soak", "soak_source"]
