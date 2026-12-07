"""Serial (one at a time, no contention) latency per route: the CPU+DB cost of one request.

    python -m tests.load.serial [--base http://127.0.0.1:8000] [-n 30]
"""
from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path

import httpx

OUT = Path(__file__).resolve().parent / "out"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("-n", type=int, default=30)
    a = ap.parse_args(argv)
    t = json.loads((OUT / "manifest.json").read_text())["tenants"][0]
    user = {"Authorization": f"Bearer {t['token']}"}
    key = {"X-API-Key": t["api_key"]}
    p = t["plants"][0]
    m110 = p["lines"][1]["machines"][0]
    room = p["storeroom_id"]
    body = {n: (OUT / f"{n}.json").read_text() for n in ("risk_300", "verdict", "copilot")}
    js = {**key, "Content-Type": "application/json"}
    calls = {
        "GET /plants": ("GET", "/plants", user, None),
        "GET /machines/{id}/devices (50)": ("GET", f"/machines/{m110['id']}/devices?limit=50", user, None),
        "GET /devices/{id}": ("GET", f"/devices/{m110['device_ids'][0]}", user, None),
        "GET coverage 110 devices": ("GET", f"/machines/{m110['id']}/coverage?storeroom_id={room}", user, None),
        "GET coverage 300 devices": ("GET", f"/machines/{t['heavy_machine_id']}/coverage?storeroom_id={room}", user, None),
        "POST /verdict (api key)": ("POST", "/verdict", js, body["verdict"]),
        "POST /risk/devices 300 (api key)": ("POST", "/risk/devices", js, body["risk_300"]),
        "POST /copilot/ask (api key)": ("POST", "/copilot/ask", js, body["copilot"]),
    }
    with httpx.Client(base_url=a.base, timeout=60) as c:
        for name, (method, url, headers, data) in calls.items():
            ms = []
            for _ in range(a.n):
                t0 = time.perf_counter()
                r = c.request(method, url, headers=headers, content=data)
                ms.append((time.perf_counter() - t0) * 1000)
                assert r.status_code == 200, (name, r.status_code, r.text[:200])
            ms.sort()
            print(f"{name:36s} med {statistics.median(ms):7.1f} ms   p95 {ms[int(len(ms) * .95) - 1]:7.1f} ms")


if __name__ == "__main__":
    main()
