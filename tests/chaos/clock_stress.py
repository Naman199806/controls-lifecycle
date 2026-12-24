"""The clock drill in small and many times over: the real collector under the real libfaketime, the clock moved back and forth.

    docker run --rm -v "$PWD/tests/chaos/out/stress:/ctl" chaos-edge python /chaos/clock_stress.py --minutes 15

Only the collector process sees the faked wall clock. The plant (plant.py) and the stand-in API (this process) keep true
time. After every move of the clock a newer reading must reach the stand-in API within ``--stall`` seconds; when none
does, the collector is asked for its thread stacks and tasks (dump.py). The run also fails when any single reading is
missing, or the collector's watchdog had to subscribe again. SIMULATED, sample data only.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import core

HERE = Path(__file__).resolve().parent
FAKETIME = os.environ.get("FAKETIME_LIB", "/usr/lib/x86_64-linux-gnu/faketime/libfaketimeMT.so.1")
ADDRESS = "ns=2;s=Filler3.GoodCount"
OFFSETS = ("+600s", "+0", "-600s", "+0", "+3600s", "+0", "-3600s", "+0")

got = {"k": 0, "at": 0.0, "batches": 0}
seen: set[int] = set()         # every reading delivered, to name any single one that went missing


class Api(BaseHTTPRequestHandler):
    """Just enough of our API for run_connection and the heartbeat."""

    def log_message(self, *a) -> None:
        pass

    def _answer(self, doc: dict) -> None:
        body = json.dumps(doc).encode()
        self.send_response(200)                 # sends a true Date header, which the collector reads for its clock skew
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        self._answer({"status": "on", "items": [{"address": ADDRESS, "machine_id": "sample", "role": "good_count",
                                                 "params": {}}]})

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path.endswith("/signals"):
            ks = [int(i["value"]) for i in body["items"] if i["address"] == ADDRESS]
            seen.update(ks)
            top = max(ks, default=0)
            got["batches"] += 1
            if top > got["k"]:
                got.update(k=top, at=time.monotonic())
        self._answer({})


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--minutes", type=float, default=15)
    ap.add_argument("--every", type=float, default=12, help="seconds between clock moves")
    ap.add_argument("--stall", type=float, default=30, help="seconds without a newer reading that count as stuck")
    a = ap.parse_args()
    ctl = Path(os.environ.get("CTL", "/ctl"))
    ctl.mkdir(parents=True, exist_ok=True)
    (ctl / "faketime").write_text("+0\n")
    server = ThreadingHTTPServer(("127.0.0.1", 8099), Api)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    (ctl / "edge.json").write_text(json.dumps({"api_url": "http://127.0.0.1:8099", "api_key": "sample",
                                               "connection_id": "00000000-0000-4000-8000-000000000001",
                                               "opcua": "opc.tcp://127.0.0.1:4840/plantsim/"}))
    plant = subprocess.Popen([sys.executable, str(HERE / "plant.py")], env={**os.environ, "PLANT_BIND": "127.0.0.1"},
                             stdout=subprocess.DEVNULL)
    faked = {**os.environ, "LD_PRELOAD": FAKETIME, "FAKETIME_TIMESTAMP_FILE": str(ctl / "faketime"),
             "FAKETIME_NO_CACHE": "1", "FAKETIME_DONT_FAKE_MONOTONIC": "1", "STATE_DIR": str(ctl / "state")}
    time.sleep(3)
    log = open(ctl / "edge.log", "w")  # noqa: SIM115
    edge = subprocess.Popen([sys.executable, str(HERE / "edge.py")], env=faked, stdout=log, stderr=log)
    stalls: list[str] = []
    try:
        start = time.monotonic()
        while got["k"] == 0 and time.monotonic() - start < 90:
            time.sleep(0.5)
        if got["k"] == 0:
            print("FAIL: no reading ever arrived")
            return 1
        n, moved_at = 0, time.monotonic()
        while time.monotonic() - start < a.minutes * 60 and not stalls:
            time.sleep(1)
            quiet = time.monotonic() - got["at"]
            if quiet > a.stall or edge.poll() is not None:
                what = (f"move {n} ({OFFSETS[(n - 1) % len(OFFSETS)]}): nothing newer than k={got['k']} for {quiet:.0f} s, "
                        f"collector {'exited' if edge.poll() is not None else 'running'}")
                stalls.append(what)
                print(f"{datetime.now():%H:%M:%S} STALL {what}", flush=True)
                if edge.poll() is None:
                    for sig in (signal.SIGUSR2, signal.SIGUSR1):
                        edge.send_signal(sig)
                        time.sleep(3)
            elif time.monotonic() - moved_at >= a.every:
                core.set_clock(ctl / "faketime", OFFSETS[n % len(OFFSETS)])
                n, moved_at = n + 1, time.monotonic()
        missing = sorted(set(range(min(seen), got["k"] + 1)) - seen)        # all before the newest must be there
        lines = (ctl / "edge.log").read_text(errors="replace").splitlines()
        healed = [ln for ln in lines if "delivery stopped" in ln]
        faults = [ln for ln in lines if "CLOCK FAULT" in ln]
        lost = [ln for ln in lines if "source lost" in ln or "status changed" in ln]
        if missing:
            stalls.append(f"{len(missing)} readings never delivered, first {missing[:5]}")
        if healed:                              # the watchdog repairing it must not hide it from this run
            stalls.append(f"the collector had to subscribe again {len(healed)} time(s): {healed[0][-200:]}")
        for what in stalls:
            print(f"FAIL {what}")
        for ln in faults[:10] + lost[:10]:
            print(ln[:250])
        print(f"{len(faults)} monotonic clock faults (harness), {len(lost)} lines about a lost link")
        print(f"{n} clock moves, {got['k']} readings, {len(missing)} missing, {len(healed)} resubscribes")
    finally:
        edge.kill()
        plant.kill()
        log.close()
        for name in ("diag.txt", "edge.log"):
            if stalls and (ctl / name).is_file():
                print(f"----- {name}\n" + (ctl / name).read_text(errors="replace")[-12000:], flush=True)
    return 1 if stalls else 0


if __name__ == "__main__":
    sys.exit(main())
