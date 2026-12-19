"""`collector doctor` for PLCs: reach, read one tag per PLC, round-trip time and the load the poll adds.

Reads one configured tag per PLC through the read-only driver. Never writes, never browses.
"""
from __future__ import annotations

import time
from typing import Any, Mapping, Sequence

from collector.doctor import Check
from collector.sources.plc import make_plc_source
from collector.sources.plc.errors import PlcError


async def check_plc(spec: Mapping[str, Any]) -> list[Check]:
    name = str(spec.get("name") or f"{spec.get('kind')} {spec.get('host')}")
    tags = [str(t) for t in spec.get("tags", [])]
    try:
        src = make_plc_source(str(spec.get("kind")), dict(spec))
    except (ValueError, PlcError) as e:
        return [Check(f"PLC {name}", False, str(e))]
    out: list[Check] = []
    try:
        t0 = time.perf_counter()
        try:
            await src.connect()
        except PlcError as e:
            return [Check(f"PLC {name} reach", False, e.message)]
        out.append(Check(f"PLC {name} reach", True, f"{src.host}:{src.port} connected in {(time.perf_counter() - t0) * 1000:.0f} ms"))
        if not tags:
            out.append(Check(f"PLC {name} read", False, "no tags configured; add at least one to test a read"))
            return out
        t1 = time.perf_counter()
        try:
            (v,) = await src.read(tags[:1])
        except PlcError as e:
            out.append(Check(f"PLC {name} read", False, e.message))
            return out
        rtt = (time.perf_counter() - t1) * 1000
        out.append(Check(f"PLC {name} read", v.good, f"{tags[0]} = {v.value!r}, round trip {rtt:.0f} ms" if v.good
                         else f"{tags[0]} did not read (bad tag name or address?); round trip {rtt:.0f} ms"))
        load = src.budget.load(len(tags), src.poll_seconds)
        within = load <= src.budget.max_requests_per_s + 1e-9
        out.append(Check(f"PLC {name} load", within,
                         f"{len(tags)} tags in {src.budget.requests_per_poll(len(tags))} request(s) every "
                         f"{src.poll_seconds:g}s = {load:.2f} requests/s (cap {src.budget.max_requests_per_s:g}/s)"
                         + ("" if within else "; raise poll_seconds or max_tags_per_packet")))
    finally:
        await src.close()
    return out


async def check_plcs(specs: Sequence[Mapping[str, Any]]) -> list[Check]:
    out: list[Check] = []
    for s in specs:
        out += await check_plc(s)
    return out


__all__ = ["check_plc", "check_plcs"]
