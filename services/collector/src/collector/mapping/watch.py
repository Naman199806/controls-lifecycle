"""Watch mapping candidates with live values and check them (brief 281, step 2).

Subscribes (read-only) to the addresses in a draft signal map for `minutes` (10 by default), records what came
back, and runs `parser.tagmap.confirm_machine` per machine. A running bit that toggles with a count that only
goes up is confirmed; anything contradictory is flagged with the reason.
"""
from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any, Awaitable, Callable, Mapping, Optional, Sequence

from parser.tagmap import MachineCheck, confirm_machine

from collector.mapping.uplink import SignalMap
from collector.sources.base import Source, Value

DEFAULT_MINUTES = 10.0


async def collect_samples(source: Source, addresses: Sequence[str], *, seconds: float, period_ms: int = 1000,
                          sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> dict[str, list[tuple[Any, Any]]]:
    got: dict[str, list[tuple[Any, Any]]] = defaultdict(list)

    def on_value(v: Value) -> None:
        if v.good:
            got[v.address].append((v.ts, v.value))

    await source.subscribe(list(addresses), on_value, period_ms=period_ms)
    try:
        await sleep(seconds)
    finally:
        await source.unsubscribe()
    return dict(got)


def check_map(signal_map: SignalMap, samples: Mapping[str, Sequence[tuple[Any, Any]]], *,
              window_minutes: float = DEFAULT_MINUTES) -> dict[str, MachineCheck]:
    """{machine key: MachineCheck}. The machine key is its id, else its name, else '(unassigned)'."""
    by_machine: dict[str, dict[str, Sequence]] = defaultdict(dict)
    pol: dict[str, dict[str, str]] = defaultdict(dict)
    for it in signal_map.items:
        key = str(it.get("machine_id") or it.get("machine_name") or "(unassigned)")
        by_machine[key][it["role"]] = samples.get(it["address"], [])
        if it.get("params", {}).get("polarity"):
            pol[key][it["role"]] = it["params"]["polarity"]
    return {k: confirm_machine(v, window_minutes=window_minutes, polarity=pol[k]) for k, v in by_machine.items()}


async def watch_and_check(source: Source, signal_map: SignalMap, *, minutes: float = DEFAULT_MINUTES,
                          period_ms: int = 1000, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                          ) -> dict[str, MachineCheck]:
    samples = await collect_samples(source, signal_map.addresses, seconds=minutes * 60, period_ms=period_ms, sleep=sleep)
    return check_map(signal_map, samples, window_minutes=minutes)


def report(checks: Mapping[str, MachineCheck]) -> dict[str, Any]:
    return {m: {"status": c.status, "roles": {r: {"status": k.status, "reasons": k.reasons, "stats": k.stats}
                                                for r, k in c.checks.items()}} for m, c in checks.items()}


__all__ = ["DEFAULT_MINUTES", "check_map", "collect_samples", "report", "watch_and_check"]
