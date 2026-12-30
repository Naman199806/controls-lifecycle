"""E2E (brief 331): a collector update, for real. Everything here is SAMPLE data.

The real API on a real Postgres (all migrations, RLS) over real HTTPS, the real release script, the real updater
(``run_update`` with ``WindowsHost``'s own download) and a stand-in exe: a small script that is run as a child process
and runs the real service start-up (``service.run_service``) plus a live OPC UA reading against plantsim. The release
key and the TLS certificate are made at run time. Only the Windows service manager is a stand-in.

release -> offer -> download over a line that drops -> verify -> install -> check-in with the new version; then a
tampered file, a wrong key and a new version that never checks in (rolled back). No reading already read is lost.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import socket
import ssl
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text

pytest.importorskip("asyncua")
uvicorn = pytest.importorskip("uvicorn")

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "services" / "plantsim" / "src", ROOT / "services" / "collector" / "packaging"):
    sys.path.insert(0, str(p))

STAFF_KEY, COLLECTOR_KEY = "e2e-update-staff", "e2e-update-collector"
SITE = "Sample line"
SPEED = 0.1                       # the updater's waits run at a tenth: 30 s settle is 3 s, 300 s check-in is 30 s
COUNT = "ns=2;s=Filler3.GoodCount"

# What "collector.exe" is here. {version} and {behaviour} differ per release; the padding lets a download be cut.
STAND_IN = '''# SAMPLE stand-in for collector.exe
import sys
VERSION, BEHAVIOUR = "{version}", "{behaviour}"
if "--version" in sys.argv:
    print(VERSION)
    raise SystemExit(0)

import asyncio, os, ssl, threading, time
from pathlib import Path
import httpx
import collector
collector.__version__ = VERSION
from collector import service as svc
from collector.config import load_config
from collector.mapping import ConnectionConfig, run_connection
from collector.sources import OpcuaSource
from collector.updates import apply_settings
from collector.updates.agent import RemoteAgent
from collector.updates.remote_config import map_path

data = Path(os.environ["SAMPLE_DATA"])
stop = threading.Event()
tls = ssl.create_default_context(cafile=os.environ["SAMPLE_CA"])
svc._transport = lambda: httpx.HTTPTransport(verify=tls)
RemoteAgent.__init__.__kwdefaults__["interval_s"] = 0.2


def watch_for_stop():
    while not (data / "stop").exists():
        time.sleep(0.05)
    stop.set()


async def read_plant(cfg):
    cid = os.environ["SAMPLE_CONNECTION"]
    while not map_path(cfg.state_dir, cid).exists():
        if stop.is_set():
            return
        await asyncio.sleep(0.05)
    base = ConnectionConfig(api_url=cfg.api_url, api_key_env=cfg.api_key_env, connection_id=cid, kind="opcua",
                            source={{}}, state_dir=cfg.state_dir, flush_interval_s=0.1, health_interval_s=0.5,
                            map_refresh_s=0.5, period_ms=100)
    halt = asyncio.Event()
    with httpx.Client(base_url=cfg.api_url, verify=tls, headers={{"X-API-Key": os.environ[cfg.api_key_env]}}) as http:
        task = asyncio.create_task(run_connection(apply_settings(base, cfg.state_dir),
                                                  source=OpcuaSource(os.environ["SAMPLE_PLC"]), http=http, stop=halt))
        while not stop.is_set() and not task.done():
            await asyncio.sleep(0.05)
        halt.set()
        await task


threading.Thread(target=watch_for_stop, daemon=True).start()
if BEHAVIOUR == "silent":                 # broken: it runs, and never reaches our API
    stop.wait()
else:
    cfg_file = data / "collector.toml"
    reader = threading.Thread(target=lambda: asyncio.run(read_plant(load_config(cfg_file))), daemon=True)
    reader.start()
    svc.run_service(cfg_file, data / "api_key.dpapi", None, stop)
    reader.join(10)
# padding {padding}
'''


def stand_in(version: str, behaviour: str = "healthy") -> bytes:
    return STAND_IN.format(version=version, behaviour=behaviour, padding="x" * 200_000).encode()


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    from store import make_engine

    eng = make_engine("postgresql+psycopg://" + url.split("://", 1)[1])
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
        for f in sorted((ROOT / "db" / "migrations").glob("0*_*.sql")):
            raw.execute(f.read_text(encoding="utf-8"))
        raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def certificate(folder: Path) -> tuple[Path, Path]:
    """A certificate for 127.0.0.1, made now and trusted only by this test."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "sample.invalid")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), True)
            .sign(key, hashes.SHA256()))
    crt, pem = folder / "tls.crt", folder / "tls.pem"
    crt.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    pem.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()))
    return crt, pem


class Plc:
    """plantsim's OPC UA server on its own loop."""

    def __init__(self) -> None:
        from plantsim.servers.opcua import OpcuaPlc

        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.plc = OpcuaPlc()
        self.run(self.plc.start())

    def run(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(30)

    def count(self, n: int) -> None:
        self.run(self.plc.put("GoodCount", n, datetime.now(timezone.utc)))

    def close(self) -> None:
        self.run(self.plc.stop())
        self.loop.call_soon_threadsafe(self.loop.stop)


@pytest.fixture
def site(engine, tmp_path, monkeypatch):
    """A sample company with one machine and connection, and its API served over HTTPS."""
    from fastapi import FastAPI, Request
    from fastapi.responses import JSONResponse
    from jobqueue.documents import LocalDocumentStore, configure_documents

    from api.core.auth import ApiKeyRecord, AuthConfig, Authenticator, InMemoryKeyStore, get_authenticator
    from api.core.errors import ErrorMiddleware, install_error_handlers
    from api.core.telemetry_ops import router as ops_router
    from api.routes import collector_fleet, collector_releases, connections
    from store import connections as store_connections
    from store import lines, machines, plants, tenant_session

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(collector_fleet, "get_engine", lambda: engine)
    documents = tmp_path / "documents"
    configure_documents(LocalDocumentStore(documents))
    user = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": user})
        tenant = conn.execute(text("insert into tenant (name) values ('Sample Update Co') returning id")).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tenant, "u": user})
    with tenant_session(engine, tenant, user) as s:
        line = lines.create(s, plants.create(s, "Sample plant").id, SITE)
        machine = machines.create(s, line.id, "Filler3")
        connection = store_connections.create(s, line.id, "opcua", "Sample PLC")

    keys = InMemoryKeyStore()
    keys.add(COLLECTOR_KEY, ApiKeyRecord(tenant_id=str(tenant), scopes=frozenset({"ingest:write"}),
                                         name="sample collector", created_by=str(user)))
    keys.add(STAFF_KEY, ApiKeyRecord(tenant_id=str(tenant), scopes=frozenset({"admin"}), name="sample staff",
                                     created_by=str(user)))
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    for router in (collector_fleet.router, collector_releases.router, connections.router, ops_router):
        app.include_router(router)
    app.dependency_overrides[get_authenticator] = lambda: Authenticator(AuthConfig(app_env="prod"), keys)
    net = {"signals": True, "cut": 0, "ranges": [], "beats": 0}

    @app.middleware("http")
    async def plant_line(request: Request, call_next):
        path = request.url.path
        if not net["signals"] and path.endswith("/collector/signals"):
            return JSONResponse({"detail": "sample outage"}, status_code=503)
        if path.endswith("collector.exe"):
            net["ranges"].append(request.headers.get("range"))
        if path == "/collector/heartbeat":
            net["beats"] += 1
        return await call_next(request)

    whole = collector_releases._read

    def read_or_drop(sha256, first, last):
        if net["cut"] > 0:
            net["cut"] -= 1
            yield next(whole(sha256, first, last))[:70_000]
            raise ConnectionError("sample: the line dropped")
        yield from whole(sha256, first, last)

    monkeypatch.setattr(collector_releases, "_read", read_or_drop)
    crt, pem = certificate(tmp_path)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, ssl_certfile=str(crt), ssl_keyfile=str(pem), log_level="critical"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    wait(lambda: server.started, "the API")
    yield {"api": f"https://127.0.0.1:{sock.getsockname()[1]}", "ca": crt, "net": net, "documents": documents,
           "connection": str(connection.id), "machine": str(machine.id)}
    server.should_exit = True
    thread.join(10)
    sock.close()
    configure_documents(None)


def wait(predicate, what, seconds=40.0):
    end = time.monotonic() + seconds
    while not predicate():
        assert time.monotonic() < end, f"timed out waiting for {what}"
        time.sleep(0.05)


def stored(engine, address):
    with engine.begin() as conn:
        return [r[0] for r in conn.execute(text("select value_num from connection_signal_all where address = :a "
                                                "order by ts"), {"a": address})]


def test_release_to_check_in_then_everything_that_can_go_wrong(engine, site, tmp_path, monkeypatch):
    import release as release_script

    from collector import signing
    from collector import updater as up
    from collector.heartbeat import read_buffers

    api, net = site["api"], site["net"]
    program, data, keys = tmp_path / "program", tmp_path / "data", tmp_path / "offline"
    for d in (program, data / "state", data / "exports"):
        d.mkdir(parents=True)
    pem, public = signing.generate_key()
    other_pem, _ = signing.generate_key()
    keys.mkdir()
    (keys / "release.pem").write_bytes(pem)
    (keys / "other.pem").write_bytes(other_pem)
    (program / signing.KEY_FILE).write_text(public)
    exe = program / "collector.exe"
    exe.write_bytes(stand_in("1.0.0"))
    (data / "collector.toml").write_text(
        f'api_url = "{api}"\napi_key_env = "COLLECTOR_API_KEY"\nfolders = ["exports"]\n'
        f'state_dir = "state"\nsite = "{SITE}"\n')
    (data / "updater.toml").write_text("settle_s = 10\n")
    tls = ssl.create_default_context(cafile=str(site["ca"]))
    plc = Plc()
    monkeypatch.setenv("COLLECTOR_API_KEY", COLLECTOR_KEY)
    monkeypatch.setenv("SAMPLE_DATA", str(data))
    monkeypatch.setenv("SAMPLE_CA", str(site["ca"]))
    monkeypatch.setenv("SAMPLE_CONNECTION", site["connection"])
    monkeypatch.setenv("SAMPLE_PLC", plc.plc.endpoint)
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(p for p in sys.path if p))

    class PlantPc(up.WindowsHost):
        """The real download and API calls; the Windows service is a child process running the installed exe."""

        process = None

        def exe_version(self, path):
            r = subprocess.run([sys.executable, str(path), "--version"], capture_output=True, text=True, check=True,
                               timeout=60)
            return r.stdout.strip()

        def service_state(self):
            return "running" if self.process and self.process.poll() is None else "stopped"

        def start_service(self):
            (data / "stop").unlink(missing_ok=True)
            with (data / "service.log").open("ab") as log:
                self.process = subprocess.Popen([sys.executable, str(exe)], stdout=log, stderr=log)

        def stop_service(self):
            if self.process is None:
                return
            (data / "stop").write_text("stop")
            try:
                self.process.wait(20)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(10)

        def sleep(self, seconds):
            time.sleep(seconds * SPEED)

        def local_hour(self):
            return 3

    host = PlantPc(verify=tls, **up.transport_settings(data))
    staff = httpx.Client(base_url=api, verify=tls, headers={"X-API-Key": STAFF_KEY}, timeout=30)

    def row():
        return next(iter(staff.get("/collector-fleet").json()["items"]), None)

    def log():
        return (data / "service.log").read_text(errors="replace")[-4000:]

    def publish(version, behaviour="healthy", key="release.pem"):
        """The founder's release script; ``other.pem`` is somebody who only has our server."""
        built = tmp_path / f"build-{version}" / "collector.exe"
        built.parent.mkdir()
        built.write_bytes(stand_in(version, behaviour))
        trusted = tmp_path / f"build-{version}" / "trusted.pub"
        signer = serialization_public(keys / key)
        trusted.write_text(signer)
        offer = release_script.make_release(
            key=keys / key, exe=built, url=release_script.api_url_for(api, version), api=api, trusted=trusted,
            out=built.parent, passphrase=lambda: b"", version=version, exe_version=lambda _: version)
        release_script.publish(offer, api, STAFF_KEY, staff, built)

    def offered(version):
        def there():
            f = data / "state" / "release-offer.json"
            try:
                return json.loads(json.loads(f.read_text())["manifest"])["version"] == version
            except (OSError, ValueError, KeyError):
                return False
        wait(there, f"the offer of {version}\n{log()}")

    def update():
        return up.run_update(program, data, host)

    try:
        host.start_service()
        wait(lambda: row() is not None, f"the first check-in\n{log()}")
        collector_id = row()["id"]
        assert staff.put(f"/collector-fleet/{collector_id}/ring", json={"ring": "canary"}).status_code == 200
        roles = [{"address": COUNT, "machine_id": site["machine"], "role": "good_count",
                  "params": {"ideal_cycle_seconds": 1}}]
        r = staff.put(f"/collector-fleet/{collector_id}/config",
                      json={"document": {"signals": {site["connection"]: roles}}, "note": "sample map"})
        assert r.status_code == 200, r.text
        plc.count(1)
        wait(lambda: 1 in stored(engine, COUNT), f"the first reading\n{log()}")
        wait(lambda: net["beats"] > 0, "a heartbeat")

        # the good release, over a line that drops once, while readings wait in the buffer
        # reading 1 is stored before the collector removes it from the buffer: start counting from an empty one
        wait(lambda: read_buffers(data / "state").buffer_depth == 0, f"reading 1 leaving the buffer\n{log()}")
        net["signals"] = False
        for n in (2, 3, 4):
            before = read_buffers(data / "state").buffer_depth
            plc.count(n)
            wait(lambda: read_buffers(data / "state").buffer_depth > before, f"count {n} in the buffer\n{log()}")
        publish("9.1.0")
        offered("9.1.0")
        assert row()["offered_version"] == "9.1.0"
        net["cut"] = 1
        res = update()
        assert res.status == "updated", f"{res.detail}\n{log()}"
        assert net["ranges"][0] is None and net["ranges"][1].startswith("bytes=")     # it went on, not over again
        wait(lambda: row()["version"] == "9.1.0", f"the check-in of the new version\n{log()}")
        wait(lambda: row()["update_status"] == "updated", "the result on the next check-in")
        net["signals"] = True
        wait(lambda: {1, 2, 3, 4} <= set(stored(engine, COUNT)), f"every reading from before the update\n{log()}")

        # a file changed where it is stored
        publish("9.2.0")
        offered("9.2.0")
        sha = json.loads(json.loads((data / "state" / "release-offer.json").read_text())["manifest"])["sha256"]
        part = site["documents"] / "platform" / "collector-releases" / sha / "0000.bin"
        part.write_bytes(part.read_bytes()[:-1] + b"!")
        res = update()
        assert res.status == "failed" and "sha256" in res.detail, res.detail
        wait(lambda: "sha256" in (row()["update_detail"] or ""), "the reason on the fleet page")
        assert row()["version"] == "9.1.0" and host.exe_version(exe) == "9.1.0"

        # a manifest signed with a key we do not hold
        publish("9.3.0", key="other.pem")
        offered("9.3.0")
        fetched = len(net["ranges"])
        res = update()
        assert res.status == "failed" and "signature does not match" in res.detail, res.detail
        assert len(net["ranges"]) == fetched                                         # nothing was downloaded
        wait(lambda: "signature does not match" in (row()["update_detail"] or ""), "the refusal on the fleet page")

        # a new version that runs but never reaches us: rolled back
        publish("9.4.0", behaviour="silent")
        offered("9.4.0")
        res = update()
        assert res.status == "rolled_back" and "never checked in" in res.detail, f"{res.detail}\n{log()}"
        assert host.exe_version(exe) == "9.1.0" and host.service_state() == "running"
        wait(lambda: row()["update_status"] == "rolled_back", f"the rollback on the fleet page\n{log()}")
        assert row()["version"] == "9.1.0" and row()["offered_version"] != "9.4.0"

        plc.count(5)
        wait(lambda: 5 in stored(engine, COUNT), f"reading goes on\n{log()}")
        assert {1, 2, 3, 4, 5} <= set(stored(engine, COUNT))
        assert plc.plc.write_attempts == []                                          # read-only toward the PLC
    finally:
        host.stop_service()
        staff.close()
        host.client.close()
        plc.close()


def serialization_public(key_file: Path) -> str:
    """The public half of a throwaway key, as ``release-key.pub`` holds it."""
    import base64

    from cryptography.hazmat.primitives import serialization

    key = serialization.load_pem_private_key(key_file.read_bytes(), password=None)
    raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode("ascii")
