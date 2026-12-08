"""E2E (brief 91): HMI alarm config export -> alarm map -> read-only OPC UA collector decodes an alarm word ->
POST /collector/events (faulted, reason = fault code) -> the lineside HMI view shows the answer.

An in-process asyncua server plays the PLC: the test writes the alarm word server-side, the way the machine
would; the collector only reads (it refuses a session that can write). Two scenarios:
  * always (CI): the API runs on the in-memory store stand-ins; the fault lands as a downtime event.
  * with STORE_TEST_DATABASE_URL: the full flow on Postgres with RLS: upload + confirm the map, the collector
    fetches it with its API key, the fault opens a downtime event, a view token shows the fault, its meaning
    and manual page, and an HMI alarm history import feeds "seen before".
"""
from __future__ import annotations

import asyncio
import os
import sys
import uuid
from pathlib import Path

import pytest

pytest.importorskip("asyncua")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(ROOT / "services" / "collector" / "tests" / "opcua"))
FIX = ROOT / "packages" / "parser" / "tests" / "hmi" / "fixtures"
KEY = "e2e-hmi-collector-key"


def collector_app(tenant_id: str, user_id: str, *routers):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.core.auth import ApiKeyRecord, AuthConfig, Authenticator, InMemoryKeyStore, get_authenticator
    from api.core.errors import ErrorMiddleware, install_error_handlers

    keys = InMemoryKeyStore()
    keys.add(KEY, ApiKeyRecord(tenant_id=tenant_id, scopes=frozenset({"ingest:write"}), name="line 1 collector",
                               created_by=user_id))
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    for r in routers:                                    # until main.py registers them (integration note)
        app.include_router(r)
    app.dependency_overrides[get_authenticator] = lambda: Authenticator(AuthConfig(app_env="prod"), keys)
    return TestClient(app, base_url="https://api.example.test", headers={"X-API-Key": KEY},
                      raise_server_exceptions=False)


async def alarm_word(plc, tag="DB_Alarms.AlarmWord1"):
    from asyncua import ua

    node = await plc.server.nodes.objects.add_variable(ua.NodeId(tag, plc.ns), tag, 0, ua.VariantType.Int32)
    plc.nodes[tag] = node
    return node.nodeid.to_string(), f"ns={plc.ns};s={{tag}}"


async def collect(plc, http, buffer, machine_id, defs, template, steps):
    """Run the alarm watcher read-only against the PLC, play `steps` (word values), upload the buffer."""
    from collector.opcua.alarms import AlarmWatcher, nodes_from_map
    from collector.opcua.readonly import ReadOnlySession
    from collector.upload import LiveUploader

    w = AlarmWatcher(buffer, nodes_from_map(machine_id, defs, template), {machine_id: defs})
    session = ReadOnlySession(plc.endpoint)
    await session.connect()
    try:
        assert await w.start(session, 100) == "subscribe"
        assert w.stats["writable_nodes"] == 0
        for value in steps:
            await plc.set("DB_Alarms.AlarmWord1", value)
            await asyncio.sleep(0.4)
    finally:
        await session.unsubscribe_all()
        await session.disconnect()
    res = await asyncio.to_thread(LiveUploader(http, buffer).flush)
    return w, res


def test_alarm_word_becomes_a_fault_event_in_memory(monkeypatch, tmp_path):
    from api.routes import collector_ingest
    from collector.upload import LiveBuffer
    from live_fake import install_fake_live
    from opcua_testserver import run, running_server
    from parser.hmi import parse_alarm_config
    from process_fake import install_fake_process
    from v3_harness import install_fake_store, make_client, principal

    from api.routes import machines, plants

    db = install_fake_store(monkeypatch)
    live = install_fake_live(monkeypatch, db, install_fake_process(monkeypatch, db))
    c, _ = make_client(plants.router, machines.router)
    pid = c.post("/plants", json={"name": "Plant 1"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Line 1"}).json()["id"]
    mid = uuid.UUID(c.post(f"/lines/{lid}/machines", json={"name": "Filler 3"}).json()["id"])
    http = collector_app(principal().tenant_id, principal().user_id, collector_ingest.router)
    defs = parse_alarm_config((FIX / "hmi_wincc_alarms.csv").read_bytes(), filename="HMIAlarms.csv").alarms

    async def scenario():
        async with running_server() as plc:
            _, tpl = await alarm_word(plc)
            buf = LiveBuffer(tmp_path / "live.sqlite3")
            try:
                return await collect(plc, http, buf, mid, defs, tpl, [0, 0b1000, 0b1001])
            finally:
                buf.close()

    w, res = run(scenario(), timeout=60)
    assert res.sent_events == 2 and w.stats["alarms_raised"] == 2
    assert [(d["live_state"], d["reason_code"], d["reason_text"]) for d in live.downtime] == [
        ("faulted", "2", "Low air pressure"), ("faulted", "1", "Infeed jam at star wheel")]
    assert live.downtime[-1]["is_open"]


# ---- the full flow on Postgres --------------------------------------------------------------------------

def _db_url() -> str:
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    from sqlalchemy import text  # noqa: F401
    from store import make_engine

    eng = make_engine(_db_url())
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.alarm_map')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [ROOT / "db" / "migrations" / "0027_hmi_alarms.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def _tenant(engine):
    from sqlalchemy import text

    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values ('HMI e2e') returning id")).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    return str(tid), str(uid)


def _library_entry(s, machine_id, code, meaning, causes, page):
    import store.fault_codes as fault_codes
    from parser.documents.fault_codes import normalize_fault_code
    from store import EvidenceIn, documents, extractions

    doc = documents.create(s, "manual", "Filler 3 manual.pdf", uuid.uuid4().hex * 2, 100, f"ref-{uuid.uuid4().hex}")
    x = extractions.propose(
        s, source_kind="manual_pdf", target_table="fault_code", source_document_id=doc.id,
        payload={"machine_id": str(machine_id), "code": code, "code_key": normalize_fault_code(code),
                 "meaning": meaning, "causes": causes, "remedy": "See manual", "page": page, "line": 1,
                 "line_end": 1, "origin": "rule"},
        confidence=0.9, model=None, evidence=[EvidenceIn("text_span", {"document_id": str(doc.id), "page": page}, "q")])
    fault_codes.confirm(s, x.id, s.user_id)


def test_hmi_alarm_flow_on_postgres(engine, monkeypatch, tmp_path):
    from api.routes import collector_ingest, hmi
    from collector.opcua.alarms import fetch_alarm_map
    from collector.upload import LiveBuffer
    from opcua_testserver import run, running_server
    from store import lines, machines, plants, tenant_session
    from v3_harness import make_client, principal

    tid, uid = _tenant(engine)
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr("api.routes.hmi.get_engine", lambda: engine)
    hmi.get_hmi_settings.cache_clear()
    hmi._bucket.cache_clear()
    with tenant_session(engine, tid, uid) as s:
        mid = machines.create(s, lines.create(s, plants.create(s, "Plant 1").id, "Line 1").id, "Filler 3").id
        _library_entry(s, mid, "1", "Bottle jammed in the infeed star wheel",
                       ["Fallen bottle at the star wheel", "Infeed sensor B12 dirty"], 42)

    # 1. An engineer uploads the WinCC alarm list, reviews it and confirms the map.
    eng, who = make_client(hmi.router)
    who.current = principal(tenant=tid, user=uid, scopes=frozenset({"plant:read", "plant:write"}))
    up = eng.post(f"/machines/{mid}/hmi/alarm-maps",
                  files={"file": ("HMIAlarms.csv", (FIX / "hmi_wincc_alarms.csv").read_bytes(), "text/csv")})
    assert up.status_code == 200, up.text
    assert up.json()["format"] == "wincc" and up.json()["review"]["unmatched_codes"] == ["17", "2"]
    assert eng.post(f"/machines/{mid}/hmi/alarm-maps/confirm", json={}).json()["confirmed"] == 3

    # 2. Last month's alarm log from the HMI (no live connection then) feeds "seen before".
    hist = eng.post(f"/machines/{mid}/hmi/alarm-history", data={"tz": "Europe/Berlin"},
                    files={"file": ("alarmlog.csv", (FIX / "hmi_wincc_alarm_log.csv").read_bytes(), "text/csv")})
    assert hist.status_code == 200 and hist.json()["imported"] == 2

    # 3. The collector fetches the confirmed map with its key and decodes the alarm word, read-only.
    http = collector_app(tid, uid, collector_ingest.router, hmi.router)
    defs = fetch_alarm_map(http, mid)
    assert {(d.number, d.tag, d.bit) for d in defs} == {("1", "DB_Alarms.AlarmWord1", 0),
                                                         ("2", "DB_Alarms.AlarmWord1", 3),
                                                         ("17", "DB_Alarms.AlarmWord2", 0)}
    assert http.post(f"/machines/{mid}/hmi/tokens", json={}).status_code == 403     # the key cannot make tokens

    async def scenario():
        async with running_server() as plc:
            await alarm_word(plc)
            buf = LiveBuffer(tmp_path / "live.sqlite3")
            try:
                return await collect(plc, http, buf, mid, defs, f"ns={plc.ns};s={{tag}}", [0, 0b1])
            finally:
                buf.close()

    _, res = run(scenario(), timeout=60)
    assert res.sent_events == 1

    # 4. The lineside HMI opens its view with a view-only token and sees the answer.
    tok = eng.post(f"/machines/{mid}/hmi/tokens", json={"label": "Line 1 HMI"}).json()
    view = http.get(f"/hmi/view/{mid}", headers={"X-HMI-Token": tok["token"], "X-API-Key": ""})
    assert view.status_code == 200, view.text
    v = view.json()
    assert v["state"] == "faulted" and v["fault_code"] == "1" and v["alarm_text"] == "Infeed jam at star wheel"
    assert v["faults"][0]["meaning"] == "Bottle jammed in the infeed star wheel" and v["faults"][0]["page"] == 42
    assert v["faults"][0]["first_checks"][0] == "Fallen bottle at the star wheel"
    assert v["seen_before"]["count"] == 1 and v["seen_before"]["last_minutes"] == 2.0
    assert v["read_only"] is True
    # another machine's view is refused with this token; a revoked token is refused
    assert http.get(f"/hmi/view/{uuid.uuid4()}", headers={"X-HMI-Token": tok["token"]}).status_code == 403
    eng.post(f"/machines/{mid}/hmi/tokens/{tok['id']}/revoke")
    assert http.get(f"/hmi/view/{mid}", headers={"X-HMI-Token": tok["token"]}).status_code == 401
