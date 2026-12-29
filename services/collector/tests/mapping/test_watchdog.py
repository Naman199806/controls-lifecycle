"""Brief 333: the collector notices by itself that nothing is being delivered. Sample data, a fake clock, no sleeping for the
rules; the runner tests use a source whose subscription dies while the link stays up."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from typing import Sequence

import httpx

from collector.mapping.config import ConnectionConfig
from collector.mapping.runner import run_connection
from collector.mapping.watchdog import DeliveryWatch
from collector.sources.base import Node, Source, Value

T0 = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)
CID = "0192e0aa-0000-7000-8000-000000000001"
COUNT, MODE = "ns=2;s=Filler3.GoodCount", "ns=2;s=Filler3.State"


class Clock:
    t = 1000.0

    def __call__(self) -> float:
        return self.t


def v(address: str, value, s: float) -> Value:
    return Value(address, value, T0 + timedelta(seconds=s))


def watch(clock: Clock, **kw) -> DeliveryWatch:
    w = DeliveryWatch(clock=clock, grace_s=10, **kw)
    w.subscribed([COUNT, MODE])
    return w


# ---- a direct read against what was delivered ---------------------------------------------------

def test_a_read_newer_than_the_last_delivery_that_stays_undelivered_is_a_stall():
    c = Clock()
    w = watch(c)
    w.delivered(v(COUNT, 5, 0))
    w.delivered(v(MODE, 1, 0))
    c.t += 5
    assert w.compare([v(COUNT, 9, 5), v(MODE, 1, 0)]) is None          # it may still be on its way
    c.t += 11
    why = w.compare([v(COUNT, 20, 16), v(MODE, 1, 0)])
    assert why is not None and COUNT in why and MODE not in why


def test_a_delivery_after_the_read_clears_the_suspicion():
    c = Clock()
    w = watch(c)
    w.delivered(v(COUNT, 5, 0))
    for i in range(1, 10):                                              # always one publish behind: healthy
        c.t += 11
        assert w.compare([v(COUNT, 5 + i + 1, i + 1)]) is None
        w.delivered(v(COUNT, 5 + i, i))


def test_a_constant_tag_is_never_a_stall_even_if_its_source_time_moves():
    c = Clock()
    w = watch(c)
    w.delivered(v(MODE, 1, 0))
    for i in range(100):
        c.t += 60
        assert w.compare([v(MODE, 1, i * 60)]) is None                  # same value: nothing was lost


def test_a_value_that_never_arrived_at_all_is_a_stall():
    c = Clock()
    w = watch(c)
    assert w.compare([v(COUNT, 1, 0)]) is None
    c.t += 11
    assert COUNT in (w.compare([v(COUNT, 1, 0)]) or "")


def test_a_source_clock_that_jumped_back_is_still_compared():
    c = Clock()
    w = watch(c)
    w.delivered(v(COUNT, 500, 3600))
    c.t += 11
    w.compare([v(COUNT, 600, 10)])                                      # older stamp, different value
    c.t += 11
    assert w.compare([v(COUNT, 700, 20)]) is not None


def test_bad_reads_are_ignored():
    c = Clock()
    w = watch(c)
    for _ in range(3):
        c.t += 30
        assert w.compare([Value(COUNT, None, T0, good=False), v(MODE, float("nan"), 0)]) is None


# ---- quiet longer than ever (sources whose read only repeats what was delivered) -----------------

def changing(w: DeliveryWatch, c: Clock, n: int = 30, every: float = 2.0, address: str = COUNT) -> None:
    for i in range(n):
        c.t += every
        w.delivered(v(address, i, i * every))


def test_tags_that_normally_change_going_quiet_longer_than_ever_is_a_stall_once():
    c = Clock()
    w = watch(c, quiet_floor_s=60)
    w.delivered(v(MODE, 1, 0))                                          # constant: does not count
    changing(w, c)
    c.t += 59
    assert w.silent() is None
    c.t += 2
    assert "no new value" in (w.silent() or "")
    w.subscribed([COUNT, MODE])
    c.t += 3600
    assert w.silent() is None                                           # once; not again until something arrives


def test_only_constant_tags_never_trip_the_quiet_rule():
    c = Clock()
    w = watch(c, quiet_floor_s=60)
    for _ in range(30):
        c.t += 2
        w.delivered(v(MODE, 1, c.t))                                    # repeated, never changes
    c.t += 86_400
    assert w.silent() is None


def test_the_quiet_rule_waits_longer_than_the_longest_quiet_seen():
    c = Clock()
    w = watch(c, quiet_floor_s=60)
    changing(w, c)
    c.t += 300                                                          # a break it has had before
    w.delivered(v(COUNT, 1000, 500))
    changing(w, c)
    c.t += 600
    assert w.silent() is None
    c.t += 400
    assert w.silent() is not None


def test_quiet_for_says_how_long_nothing_new_arrived():
    c = Clock()
    w = watch(c, quiet_after_s=120)
    w.delivered(v(COUNT, 1, 0))
    c.t += 119
    assert w.quiet_for() is None
    c.t += 2
    assert w.quiet_for() == 121
    w.delivered(v(COUNT, 2, 121))
    assert w.quiet_for() is None


# ---- the runner ---------------------------------------------------------------------------------

class Api:
    def __init__(self) -> None:
        self.stored: dict[tuple[str, str], object] = {}
        self.health: list[dict] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/collector/map"):
            return httpx.Response(200, json={"status": "on", "items": [
                {"address": a, "machine_id": "m1", "role": "good_count", "params": {}} for a in (COUNT, MODE)]})
        body = json.loads(req.content)
        if req.url.path.endswith("/collector/signals"):
            for i in body["items"]:
                self.stored[(i["address"], i["ts"])] = i["value"]
        if req.url.path.endswith("/collector/health"):
            self.health.append(body)
        return httpx.Response(200, json={})


class Plc(Source):
    """A link that stays up (check() passes, read() answers) while the subscription can be killed."""

    kind = "opcua"

    def __init__(self) -> None:
        super().__init__()
        self.values = {COUNT: v(COUNT, 0, 0), MODE: v(MODE, 1, 0)}
        self.callback = None
        self.subscriptions = 0

    async def connect(self) -> None: ...

    async def close(self) -> None:
        self.callback = None

    async def browse(self, path=None):
        return [Node(COUNT, "Filler3/GoodCount")]

    async def read(self, addresses: Sequence[str]):
        return [self.values[a] for a in addresses]

    async def subscribe(self, addresses, callback, *, period_ms=1000) -> None:
        self.subscriptions += 1
        self.callback = callback
        for a in addresses:
            callback(self.values[a])

    async def unsubscribe(self) -> None:
        self.callback = None

    def kill(self) -> None:
        self.callback = None

    def publish(self, k: int) -> None:
        self.values[COUNT] = v(COUNT, k, k)
        if self.callback:
            self.callback(self.values[COUNT])


def run(tmp_path, scenario) -> tuple[Plc, Api, dict]:
    src, api, stats = Plc(), Api(), {}
    cfg = ConnectionConfig(api_url="https://api.example.test", api_key_env="K", connection_id=CID, kind="opcua",
                           source={}, state_dir=tmp_path, flush_interval_s=0.02, health_interval_s=0.05,
                           map_refresh_s=0.05, watch_every_s=0.05, watch_grace_s=0.2, quiet_after_s=0.3)

    async def main() -> None:
        stop = asyncio.Event()
        http = httpx.Client(base_url=cfg.api_url, transport=httpx.MockTransport(api))
        task = asyncio.create_task(run_connection(cfg, source=src, http=http, stop=stop, stats_out=stats))
        while not src.callback:
            await asyncio.sleep(0.01)
        try:
            await scenario(src, api)
        finally:
            stop.set()
            await task

    asyncio.run(asyncio.wait_for(main(), 20))
    return src, api, stats


def test_a_dead_subscription_on_a_live_link_is_replaced_and_the_current_value_arrives(tmp_path):
    async def scenario(src, api):
        for k in range(1, 6):
            src.publish(k)
            await asyncio.sleep(0.03)
        src.kill()
        for k in range(6, 40):
            src.publish(k)
            await asyncio.sleep(0.03)
        await asyncio.sleep(0.2)

    src, api, stats = run(tmp_path, scenario)
    assert src.subscriptions >= 2
    assert 39 in api.stored.values()
    assert stats["resubscribes"] >= 1
    told = [h["resubscribed"] for h in api.health if h.get("resubscribed")]
    assert told and COUNT in told[-1]["reason"] and told[-1]["ago_s"] >= 0 and told[-1]["count"] >= 1


def test_a_constant_tag_causes_no_resubscribe_and_health_says_quiet_not_up(tmp_path):
    async def scenario(src, api):
        await asyncio.sleep(1.2)

    src, api, stats = run(tmp_path, scenario)
    assert src.subscriptions == 1 and stats["resubscribes"] == 0
    assert api.health[-1]["status"] == "quiet" and api.health[-1]["quiet_for_s"] >= 0.3
    assert "resubscribed" not in api.health[-1]


def test_health_says_up_while_values_are_delivered(tmp_path):
    late: list[dict] = []

    async def scenario(src, api):
        for k in range(1, 45):
            src.publish(k)
            await asyncio.sleep(0.04)
            if k == 15:                      # past quiet_after_s: only delivered values can keep it "up" from here
                before = len(api.health)
        late.extend(api.health[before:])     # not the last report of all: a slow disk while closing can outlast 0.3 s

    run(tmp_path, scenario)
    up = [h for h in late if h["status"] == "up"]
    assert up and all("quiet_for_s" not in h for h in up)


# ---- polled sources -----------------------------------------------------------------------------

def test_a_polled_source_whose_cursor_ran_ahead_delivers_again_after_a_resubscribe():
    class Polled(Source):
        kind = "mes_rest"
        poll_seconds = 0.01
        now = v(COUNT, 1, 3600)

        async def connect(self): ...

        async def close(self): ...

        async def browse(self, path=None):
            return []

        async def read(self, addresses):
            return [self.now]

    async def main() -> list:
        src, got = Polled(), []
        await src.subscribe([COUNT], lambda x: got.append(x.value), period_ms=10)
        await asyncio.sleep(0.05)
        src.now = v(COUNT, 2, 10)                                        # its clock was put right: older than the cursor
        await asyncio.sleep(0.05)
        assert got == [1]
        src._rewind({COUNT: src.now.ts})
        src.now = v(COUNT, 3, 11)
        await asyncio.sleep(0.05)
        await src.unsubscribe()
        return got

    assert asyncio.run(main()) == [1, 3]


def test_the_same_value_again_is_not_a_delivery():
    """A broker's retained messages, or the values sent again on a new subscription, are nothing new."""
    c = Clock()
    w = watch(c, quiet_floor_s=60, quiet_after_s=120)
    changing(w, c)
    last = v(COUNT, 29, 29 * 2.0)
    c.t += 61
    assert w.silent() is not None
    w.subscribed([COUNT, MODE])
    w.delivered(last)
    c.t += 3600
    assert w.silent() is None                   # still the same quiet spell
    assert w.quiet_for() >= 3661


def test_a_collector_that_is_still_connecting_does_not_say_down(tmp_path):
    """A start or a restart is not a lost machine: "down" is said after an attempt that failed, never before one ended."""
    fails = [True, False]

    class Slow(Plc):
        async def connect(self) -> None:
            await asyncio.sleep(0.3)                                     # several health intervals
            if fails and fails.pop():
                raise OSError("refused")

    cfg = ConnectionConfig(api_url="https://api.example.test", api_key_env="K", connection_id=CID, kind="opcua",
                           source={}, state_dir=tmp_path, flush_interval_s=0.02, health_interval_s=0.05,
                           map_refresh_s=0.05, reconnect_max_s=0.2)

    async def statuses(until: str) -> list[str]:
        api, stop = Api(), asyncio.Event()
        http = httpx.Client(base_url=cfg.api_url, transport=httpx.MockTransport(api))
        task = asyncio.create_task(run_connection(cfg, source=Slow(), http=http, stop=stop))
        while not any(h["status"] == until for h in api.health):
            await asyncio.sleep(0.01)
        stop.set()
        await task
        return [h["status"] for h in api.health]

    first = asyncio.run(asyncio.wait_for(statuses("up"), 20))
    assert "down" not in first
    fails.append(True)
    assert asyncio.run(asyncio.wait_for(statuses("down"), 20))[0] == "down"
