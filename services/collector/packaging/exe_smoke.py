"""Does the BUILT collector.exe read live sources? (brief 334). Windows; run by .github/workflows/collector-installer.yml.

    python packaging/exe_smoke.py dist/collector.exe          (from services/collector, after pip install -e .[dev])

Everything is SIMULATED and on 127.0.0.1: an OPC UA server (plantsim), an MQTT broker with a Sparkplug B edge node, a
SQLite database, a Modbus TCP PLC, and a stand-in for our API. The exe is set up with its own commands
(`connection set`, password through DPAPI) and started with `run`, which is what the service does. It passes when each
source's values arrive, and when a PostgreSQL source with a stored password fails at the network, not for a missing part.
"""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import shutil
import subprocess
import traceback
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services" / "plantsim" / "src"))
sys.path.insert(0, str(ROOT / "services" / "collector" / "tests" / "sources" / "plc"))

from plantsim.servers.mqtt import SparkplugEdge  # noqa: E402
from plantsim.servers.opcua import OpcuaPlc  # noqa: E402
from sims import ModbusSim  # noqa: E402

IDS = {k: f"0192e0aa-0000-7000-8000-00000000000{i}" for i, k in enumerate(("opcua", "mqtt", "sql", "plc", "postgres"), 1)}
READING = ("opcua", "mqtt", "sql", "plc")
PASSWORD = "sample-smoke-" + "password"
KEY = "sample-smoke-" + "key"

browsed: dict[str, list[str]] = {}
values: dict[str, set] = {i: set() for i in IDS.values()}
health: dict[str, dict] = {}


class Api(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code: int, doc) -> None:
        body = json.dumps(doc).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/collector/connections"):
            return self._send(200, {"items": [
                {"id": cid, "kind": "sql" if k == "postgres" else k, "endpoint_label": k, "line_name": "Sample line",
                 "status": "on"} for k, cid in IDS.items()], "next_cursor": None})
        if self.path.endswith("/collector/map"):
            cid = self.path.split("/")[2]
            return self._send(200, {"status": "on", "items": [
                {"address": a, "machine_id": "m", "role": "speed", "params": {}} for a in browsed.get(cid, [])]})
        return self._send(404, {})

    def do_POST(self):
        doc = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        parts = self.path.split("/")
        if len(parts) == 5 and parts[1] == "connections":
            cid, what = parts[2], parts[4]
            if what == "browse" and doc["ok"]:
                browsed[cid] = [i["address"] for i in doc["items"]]
            elif what == "signals":
                values[cid].update((i["address"], str(i["value"])) for i in doc["items"])
            elif what == "health":
                health[cid] = doc
            return self._send(200, {})
        return self._send(404, {})


def plant(tmp: Path, ready: threading.Event, ports: dict, stop: threading.Event) -> None:
    """The simulated sources, each value changing a few times a second."""
    db = sqlite3.connect(tmp / "line.db")
    db.execute("create table signals (address text, ts text, value real)")
    db.execute("insert into signals values ('Sample.Speed', ?, 0)", (datetime.now(timezone.utc).isoformat(),))
    db.commit()
    edge = SparkplugEdge()
    edge.connect()

    async def main() -> None:
        opc = OpcuaPlc()
        await opc.put("GoodCount", 0, datetime.now(timezone.utc))
        await opc.start()
        holding = {100: 0}
        modbus = await ModbusSim(holding=holding).start()
        ports.update(opcua=opc.endpoint, mqtt=edge.port, plc=modbus.port)
        ready.set()
        n = 0
        while not stop.is_set():
            n += 1
            ts = datetime.now(timezone.utc)
            await opc.put("GoodCount", n, ts)
            holding[100] = n
            db.execute("insert into signals values ('Sample.Speed', ?, ?)", (ts.isoformat(), n))
            db.commit()
            if n % 3 == 1:                    # names are learned from births: well inside listen_seconds
                edge.birth(ts)
            edge.put("Counts/Good", n, ts)
            await asyncio.sleep(0.3)

    asyncio.run(main())


def main(exe: str) -> int:
    subprocess.run([exe, "selftest"], check=True, timeout=120)
    tmp = Path(tempfile.mkdtemp(prefix="exe-smoke-"))
    ready, stop, ports = threading.Event(), threading.Event(), {}
    threading.Thread(target=plant, args=(tmp, ready, ports, stop), daemon=True).start()
    assert ready.wait(60), "the simulated plant did not start"
    api = ThreadingHTTPServer(("127.0.0.1", 0), Api)
    threading.Thread(target=api.serve_forever, daemon=True).start()

    config = tmp / "collector.toml"
    config.write_text(f'api_url = "http://127.0.0.1:{api.server_port}"\napi_key_env = "COLLECTOR_API_KEY"\n'
                      f'allow_insecure_http = true\nfolders = []\nstate_dir = "state"\n', encoding="utf-8")
    (tmp / "allow.toml").write_text(
        '[queries.signals]\nsql = "SELECT address, ts, value FROM signals WHERE ts > :since ORDER BY ts"\n'
        'params = ["since"]\nentity = "signals"\n', encoding="utf-8")
    env = {**os.environ, "COLLECTOR_API_KEY": KEY}
    fast = ["flush_interval_s=0.5", "health_interval_s=1", "map_refresh_s=1"]
    setups = {
        "opcua": [f"endpoint={ports['opcua']}"],
        "mqtt": ["host=127.0.0.1", f"port={ports['mqtt']}", "tls=false", "listen_seconds=3"],
        "sql": ["dialect=sqlite", f"sqlite_path={tmp / 'line.db'}", f"allow_list={tmp / 'allow.toml'}",
                "query=signals", "poll_seconds=1"],
        "plc": ["protocol=modbus", "host=127.0.0.1", f"port={ports['plc']}", "tags=hr:100", "poll_seconds=0.5"],
        "postgres": ["dialect=postgres", f"allow_list={tmp / 'allow.toml'}", "query=signals"],
    }
    for name, settings in setups.items():
        argv = [exe, "connection", "set", IDS[name], "--config", str(config), "--kind",
                "sql" if name == "postgres" else name]
        for item in [*settings, *fast]:
            argv += ["--set", item]
        secret = None
        if name == "postgres":
            argv.append("--secret-stdin")
            secret = f"host=127.0.0.1 port=1 user=reader password={PASSWORD} connect_timeout=3\n"
        subprocess.run(argv, input=secret, text=True, check=True, env=env, timeout=120)

    log = (tmp / "run.log").open("w", encoding="utf-8")
    run = subprocess.Popen([exe, "run", "--config", str(config)], env=env, stdout=log, stderr=subprocess.STDOUT)
    try:
        end = time.monotonic() + 120
        while time.monotonic() < end:
            assert run.poll() is None, "collector.exe run stopped by itself"
            if (all(len(values[IDS[k]]) >= 3 for k in READING)
                    and health.get(IDS["postgres"], {}).get("status") == "down"):
                break
            time.sleep(0.5)
    finally:
        # A one-file exe is a launcher and a child: stopping only the launcher leaves the collector running.
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(run.pid)], capture_output=True)
        run.wait(30)
        stop.set()
        log.close()
    got = {k: len(values[v]) for k, v in IDS.items()}
    print("addresses browsed per source:", {k: len(browsed.get(v, [])) for k, v in IDS.items()})
    print("values received per source:", got)
    print("health:", {k: (health.get(v, {}).get("status"), health.get(v, {}).get("error")) for k, v in IDS.items()})
    failed = [k for k in READING if got[k] < 3]
    postgres = health.get(IDS["postgres"], {})
    if postgres.get("status") != "down" or "OperationalError" not in str(postgres.get("error")):
        failed.append(f"postgres ({postgres.get('error')})")
    assert PASSWORD not in json.dumps(health), "the password left the PC"
    api.shutdown()
    if failed:
        print((tmp / "run.log").read_text(encoding="utf-8", errors="replace")[-20000:])
        print(f"FAILED: {failed}")
        return 1
    print("the built exe reads OPC UA, MQTT, SQL and a native PLC, and has the PostgreSQL driver")
    shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    code = 1
    try:
        code = main(str(Path(sys.argv[1]).resolve()))
    except BaseException:
        traceback.print_exc()
    # Not sys.exit: a passed run once failed here, when a server thread still held stderr as Python shut down.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)
