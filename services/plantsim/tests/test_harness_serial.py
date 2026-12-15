"""Brief 210: the API stand-in is used by two collectors at once. Its in-memory store is not thread safe (two rebuilds overwrote
each other's stops, one lost stop in about twenty rig runs), so the harness lets one request through at a time."""
from __future__ import annotations

import threading
import time

pytest_plugins: list[str] = []


class Inner:
    def __init__(self) -> None:
        self.now = self.peak = 0
        self.mu = threading.Lock()

    def post(self, *a, **kw):
        with self.mu:
            self.now += 1
            self.peak = max(self.peak, self.now)
        time.sleep(0.01)
        with self.mu:
            self.now -= 1
        return "ok"


def test_two_collectors_never_hit_the_api_stand_in_at_the_same_time():
    from plantsim.harness import GatedHttp
    inner = Inner()
    http = GatedHttp(inner)
    threads = [threading.Thread(target=lambda: [http.post("/x") for _ in range(10)]) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert inner.peak == 1
