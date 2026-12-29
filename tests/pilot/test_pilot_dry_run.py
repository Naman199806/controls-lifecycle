"""The whole pilot, end to end, in one scripted run (brief 285).

Each pilot piece is tested alone. A real pilot crosses all of them: install, connect, map, run for 30 days, prove, sign off.
This rehearses that path so nothing breaks between the pieces. Ten hops, in order, each timed and each asserting that numbers
agree (273) and no sample is lost or stored twice (283):

   1 simulators       an OPC UA server (plantsim) and an S7 PLC simulator (280) start; both are read, neither is written
   2 install         the collector config 277 writes, the API key it needs, `doctor` green, the PLC added and checked (280)
   3 map tags        281 suggests the mapping from a PLC program with its evidence, a person fixes one, 10 minutes of live
                     values confirm it
   4 live shift      a shift over real OPC UA with the cable pulled: the stops the API stores are the stops that happened
   5 30 days         30 compressed days through the collector's store-and-forward edge (283), with the network down for
                     90 minutes, an answer lost, and a restart: not one sample lost or stored twice
   6 live numbers    live OEE of the first closed shift equals the end-of-shift OEE (brief 284)
   7 weekly + score  the weekly review for each week and the pilot scorecard (278) against a locked 28-day baseline
   8 numbers agree   the same week, on the ground truth, in the rules, on the API and in the scorecard
   9 sign-off        the plant manager approves, the case-study draft and the LOI pack are exported from approved numbers only
  10 IT self-check   the live self-check (276) on a real database is green

The report (each hop, its time, and where it broke in plain words) goes to PILOT_REPORT_DIR and the job summary.

SIMULATED. Synthetic data, simulators on localhost, nothing leaves the machine, nothing is written to a plant system.
"""
from __future__ import annotations

import asyncio
import io
import os
import struct
import sys
import tempfile
import threading
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

pytest.importorskip("asyncua")
pytest.importorskip("amqtt")
pytest.importorskip("plantsim")

from hops import BUDGET_S, DryRun, HopFailure, HopSkipped  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
UTC = timezone.utc
TAGMAP = ROOT / "packages" / "parser" / "tests" / "fixtures" / "tagmap"
GO_LIVE = date(2027, 2, 1)                           # a Monday
START = datetime(2027, 2, 1, 0, 0, 20, tzinfo=UTC)   # off the hour edge, like every plantsim shift
DAYS = 30
BASELINE_DAYS = 28
AS_OF = GO_LIVE + timedelta(days=DAYS - 1)
PLAN = [("simulators", "Start the simulators"), ("install", "Install the collector"), ("map", "Map the tags"),
        ("live_shift", "A live shift over OPC UA"), ("stream", "30 days through the edge"),
        ("live_numbers", "Live numbers (284)"), ("proof", "Weekly review and pilot scorecard"),
        ("agree", "Numbers agree everywhere"), ("signoff", "Sign-off and case study"),
        ("it_check", "IT self-check")]


class SimHost:
    """The simulated plant: servers that live on their own event loop, in their own thread, across hops."""

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()

    def run(self, coro, timeout: float = 60.0):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)

    def close(self) -> None:
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(5)


class FakeProtector:
    def protect(self, data: bytes) -> bytes:
        return bytes(b ^ 0x33 for b in data)

    def unprotect(self, blob: bytes) -> bytes:
        return bytes(b ^ 0x33 for b in blob)


def report_dir() -> Path:
    return Path(os.environ.get("PILOT_REPORT_DIR") or tempfile.mkdtemp(prefix="pilot-dry-run-"))


# ------------------------------------------------------------------------------------------------------------------

def test_the_whole_pilot_end_to_end(monkeypatch, tmp_path):
    host, run, S = SimHost(), DryRun(PLAN), {}
    out = report_dir()
    try:
        run.step("simulators", lambda h: hop_simulators(h, host, S))
        run.step("install", lambda h: hop_install(h, host, S, monkeypatch, tmp_path))
        run.step("map", lambda h: hop_map(h, S, tmp_path))
        run.step("live_shift", lambda h: hop_live_shift(h))
        run.step("stream", lambda h: hop_stream(h, S, tmp_path))
        run.step("live_numbers", lambda h: hop_live_numbers(h, S))
        run.step("proof", lambda h: hop_proof(h, S))
        run.step("agree", lambda h: hop_agree(h, S))
        run.step("signoff", lambda h: hop_signoff(h, S, out))
        run.step("it_check", lambda h: hop_it_check(h, S, monkeypatch))
    finally:
        try:
            hop_stop_simulators(host, S)
        finally:
            host.close()
        md, _ = run.write(out)
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary, "a", encoding="utf-8") as f:
                f.write(md.read_text(encoding="utf-8"))
    assert run.ok, "\n" + run.to_markdown()
    assert run.total_seconds <= BUDGET_S, f"the dry run took {run.total_seconds:.0f} s, over the {BUDGET_S // 60} minute budget"


# ---- 1 simulators ---------------------------------------------------------------------------------------------------

def hop_simulators(h, host: SimHost, S: dict) -> None:
    from collector.sources import OpcuaSource
    from collector.sources.plc.doctor import check_plc
    from plantsim.servers.opcua import OpcuaPlc
    from sims import S7Sim

    plc = OpcuaPlc()
    host.run(plc.start())
    S["opcua"] = plc

    async def read_opcua():
        src = OpcuaSource(plc.endpoint)
        await src.connect()
        try:
            return await src.read([plc.node_id("State"), plc.node_id("GoodCount")])
        finally:
            await src.close()

    vals = host.run(read_opcua())
    h.expect(len(vals) == 2 and all(v.good for v in vals), "the simulated OPC UA server did not answer a read with good values.")
    h.note(f"OPC UA server up at {plc.endpoint}; State and GoodCount read with good quality")

    db1 = bytearray(32)
    struct.pack_into(">H", db1, 0, 1)                          # DB1.DBW0 = machine state 1 (running)
    struct.pack_into(">i", db1, 4, 12345)                      # DB1.DBD4 = good count
    s7 = host.run(S7Sim({1: db1}, bytearray(64)).start())
    S["s7"] = s7
    checks = asyncio.run(check_plc({"name": "Filler S7-1500", "kind": "siemens", "host": "127.0.0.1", "port": s7.port,
                                    "rack": 0, "slot": 1, "tags": ["DB1.DBW0", "DB1.DBD4"]}))
    bad = [c for c in checks if not c.ok]
    h.expect(not bad, "the S7 simulator could not be read by `collector doctor`: " + "; ".join(f"{c.name}: {c.detail}" for c in bad))
    h.note("S7 simulator up; doctor reached it, read a tag and measured the poll load: " + checks[1].detail)


def hop_stop_simulators(host: SimHost, S: dict) -> None:
    for name in ("opcua", "s7"):
        sim = S.get(name)
        if sim is not None:
            try:
                host.run(sim.stop(), 20)
            except Exception:  # noqa: BLE001 - tearing down a simulator must not hide the real result
                pass


# ---- 2 install --------------------------------------------------------------------------------------------------------

class Keys:
    """In-memory API keys shared by the /api-keys routes and the key authenticator (as in tests/e2e/test_collector_install_flow.py)."""

    def __init__(self, api_keys):
        from uuid import UUID, uuid4
        self.m, self.rows, self._uuid, self._uuid4 = api_keys, {}, UUID, uuid4
        self.KEY_PREFIX, self.hash_key = api_keys.KEY_PREFIX, api_keys.hash_key

    def create(self, tenant_id, user_id, name, scopes, line_ids=None):
        key = self.m.generate_key()
        row = self.m.ApiKey(id=self._uuid4(), tenant_id=self._uuid(tenant_id), name=name, prefix=key[:8], scopes=tuple(scopes),
                            created_by=self._uuid(user_id), created_at=datetime.now(UTC), hash=self.hash_key(key),
                            line_ids=None if line_ids is None else tuple(line_ids))
        self.rows[row.id] = row
        return row, key

    def lookup_by_hash(self, s, digest):
        return next((r for r in self.rows.values() if r.hash == digest), None)

    def touch_last_used(self, s, key_id):
        return True


def hop_install(h, host: SimHost, S: dict, monkeypatch, tmp_path: Path) -> None:
    from contextlib import contextmanager
    from uuid import uuid4

    from fastapi.testclient import TestClient

    import collector.service as svc
    from collector.config import load_config
    from collector.sources.plc.doctor import check_plcs

    monkeypatch.setenv("APP_ENV", "dev")
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.delenv("INGEST_API_KEY", raising=False)
    from api.core.auth import AuthConfig, Authenticator, Principal, get_authenticator
    from api.core.auth_store_keys import StoreKeyStore
    from api.main import app
    from api.routes import api_keys as routes
    from jobqueue.status import MemoryJobStore, set_store
    from store import api_keys

    tenant, user = str(uuid4()), str(uuid4())
    set_store(MemoryJobStore())
    from api.routes import jobs

    sent: dict[str, str] = {}                                               # no database here: who sent which job
    monkeypatch.setattr(jobs, "_note_job", lambda principal, job_id: sent.__setitem__(job_id, principal.key_id))
    monkeypatch.setattr(jobs, "_sent_by", lambda principal, job_id: sent.get(job_id) == principal.key_id)
    line = str(uuid4())                                                     # a sample line id
    if not any(getattr(r, "path", "") == "/api-keys" for r in app.routes):
        app.include_router(routes.router)
    keys = Keys(api_keys)

    @contextmanager
    def session():
        yield object()

    class AdminOrKey(Authenticator):
        def authenticate(self, request):
            if request.headers.get("x-api-key"):
                return super().authenticate(request)
            return Principal("user", user, tenant, frozenset({"admin"}))

    auth = AdminOrKey(AuthConfig(), StoreKeyStore(session, repo=keys))
    app.dependency_overrides[get_authenticator] = lambda: auth
    app.dependency_overrides[routes.get_api_key_repo] = lambda: keys
    try:
        admin = TestClient(app)
        exports = tmp_path / "exports"
        exports.mkdir()
        paths = svc.InstallPaths(program_dir=tmp_path / "pf", data_dir=tmp_path / "pd")

        def doctor() -> tuple[int, str]:
            lines: list[str] = []
            code = svc.doctor(paths.config_file, paths, FakeProtector(), env={}, network_check=lambda cfg: [], emit=lines.append,
                              http_factory=lambda cfg, key: TestClient(app, base_url="https://api.example.test",
                                                                       headers={"X-API-Key": key}))
            return code, "\n".join(lines)

        narrow = admin.post("/api-keys", json={"name": "collector", "scopes": ["jobs:read"], "line_ids": [line]}).json()["key"]
        svc.first_run(paths, FakeProtector(), api_url="https://api.example.test", api_key=narrow, folders=[str(exports)])
        text = paths.config_file.read_text(encoding="utf-8")
        h.expect(narrow not in text and narrow.encode() not in paths.key_file.read_bytes(),
                 "the API key was found in the clear in the collector's config or key file; it must be encrypted at rest.")
        code, said = doctor()
        h.expect(code == 1 and "[FAIL] scope ingest:write" in said and "collector configure --key-only" in said,
                 "`collector doctor` did not catch a key that cannot send data, or did not say how to fix it.")
        h.note("a key without the ingest scope is caught by doctor, with the fix named")

        good = admin.post("/api-keys", json={"name": "collector-2", "scopes": ["ingest:write", "jobs:read"],
                                             "line_ids": [line]}).json()["key"]
        svc.save_api_key(paths.key_file, good, FakeProtector())
        code, said = doctor()
        h.expect(code == 0, "`collector doctor` is not green after the right key was installed:\n" + said)

        with open(paths.config_file, "a", encoding="utf-8") as f:       # what the plant's IT adds for a PLC (docs/collector.md)
            f.write(f'\n[[plc]]\nname = "Filler S7-1500"\nkind = "siemens"\nhost = "127.0.0.1"\nport = {S["s7"].port}\n'
                    'rack = 0\nslot = 1\ntags = ["DB1.DBW0"]\nmax_requests_per_s = 5\n')
        cfg = load_config(paths.config_file, check_folders=False)
        h.expect(len(cfg.plcs) == 1, "the PLC table added to the collector config was not read back.")
        plc_checks = asyncio.run(check_plcs(cfg.plcs))
        h.expect(all(c.ok for c in plc_checks), "doctor could not reach or read the configured PLC: "
                 + "; ".join(f"{c.name}: {c.detail}" for c in plc_checks if not c.ok))
        h.note("config written, key encrypted, doctor green, PLC added and read within its poll budget")
    finally:
        app.dependency_overrides.pop(get_authenticator, None)
        app.dependency_overrides.pop(routes.get_api_key_repo, None)


# ---- 3 map tags -------------------------------------------------------------------------------------------------------

def hop_map(h, S: dict, tmp_path: Path) -> None:
    from collector.mapping import load_signal_map, save_signal_map
    from collector.mapping.watch import report, watch_and_check
    from collector.sources import Node, Source, Value
    from parser.tagmap import ROLES, suggest_mappings

    machines = [{"id": "m-filler", "name": "Filler 2"}, {"id": "m-capper", "name": "Capper 1"}]
    s = suggest_mappings(TAGMAP / "packaging_line.L5X", machines=machines)
    filler = next((m for m in s.machines if m.machine == "Filler"), None)
    h.expect(filler is not None, "281 found no Filler machine in the PLC program.")
    items = []
    for role in ROLES:
        c = filler.best(role)
        h.expect(c is not None and c.evidence, f"281 proposed no {role.replace('_', ' ')} tag, or none with the rung or comment "
                                               "it came from, for the Filler.")
        items.append({"address": c.address, "machine_id": filler.machine_id, "machine_name": "Filler", "role": role,
                      "polarity": c.polarity, "ideal_cycle_seconds": 0.6 if role == "good_count" else None})
    # "fix the few": the review adds the reject counter, which the program names but 281 does not propose
    items.append({"address": "Program:Filler.Reject_Count", "machine_id": filler.machine_id, "machine_name": "Filler",
                  "role": "reject_count"})
    path = tmp_path / "signal-map.toml"
    saved = save_signal_map(path, [{k: v for k, v in it.items() if v is not None} for it in items])
    sm = load_signal_map(path)
    h.expect(saved == len(sm.items) == 6, f"the saved collector map holds {len(sm.items)} signals, not the 6 that were accepted.")
    S["map_items"] = [i for i in sm.items if i["role"] in ("run_state", "good_count", "fault_code", "reject_count")]

    class SimPlc(Source):
        kind = "opcua"

        def __init__(self):
            super().__init__()
            self.cb, self.addrs, self.t0 = None, [], datetime(2027, 1, 20, 8, tzinfo=UTC)

        async def connect(self): ...
        async def close(self): ...
        async def browse(self, path=None): return [Node(i["address"], i["address"]) for i in sm.items]
        async def read(self, addresses): return [Value(a, 0, self.t0) for a in addresses]

        async def subscribe(self, addresses, callback, *, period_ms=1000):
            self.addrs, self.cb = list(addresses), callback

        async def unsubscribe(self): ...

        def play(self, seconds: int, step: int = 30):
            by_role = {i["address"]: i for i in sm.items}
            running = lambda t: 1 if (t // 120) % 2 == 0 else 0  # noqa: E731
            for t in range(0, seconds + 1, step):
                for a in self.addrs:
                    role, pol = by_role[a]["role"], by_role[a].get("params", {}).get("polarity")
                    v = {"run_state": running(t), "fault_code": 0, "reject_count": t // 600,
                         "good_count": 3 * sum(1 for x in range(0, t + 1, step) if running(x)),
                         "cycle_complete": 1 if running(t) and t % 60 == 0 else 0,
                         "e_stop": 0 if pol == "true_means_stopped" else 1}[role]
                    self.cb(Value(a, v, self.t0 + timedelta(seconds=t)))

    plc = SimPlc()

    async def fake_sleep(seconds):
        plc.play(int(seconds))

    checks = asyncio.run(watch_and_check(plc, sm, minutes=10, sleep=fake_sleep))
    rep = report(checks)
    h.expect(checks["m-filler"].status == "confirmed",
             "ten minutes of live values did not confirm the suggested Filler mapping: "
             + "; ".join(f"{r}: {v['status']} {v['reasons']}" for r, v in rep["m-filler"]["roles"].items() if v["status"] != "confirmed"))
    h.expect(not [n for n in dir(SimPlc) if "write" in n.lower() or "set_" in n.lower()], "the simulated PLC has a write call.")
    h.note(f"{saved} signals saved to the collector map; the Filler's {len(rep['m-filler']['roles'])} roles confirmed by 10 minutes of values")


# ---- 4 a live shift over OPC UA ------------------------------------------------------------------------------------------

def hop_live_shift(h) -> None:
    from plantsim.rig import Rig
    from plantsim.scenario import get_scenario

    r = asyncio.run(asyncio.wait_for(Rig(get_scenario("network_drop")).run(), 300))
    failed = [c for c in r.checks if not c.ok]
    h.expect(r.error is None, f"the live shift crashed: {r.error}")
    h.expect(r.checks and not failed, "the stops or counts the API stored differ from what the simulated line did: "
             + "; ".join(f"{c.name} ({c.detail})" for c in failed))
    h.note(f"{len(r.truth.stops)} stops on an 8 hour shift with the cable pulled for 5 minutes; "
           f"{len(r.checks)} checks against ground truth passed")


# ---- 5 30 days through the edge ----------------------------------------------------------------------------------------

def hop_stream(h, S: dict, tmp_path: Path) -> None:
    from plantsim.checks import stored_stops, true_stops
    from plantsim.compare import availability, check_count, check_stops
    from plantsim.harness import ApiHarness

    import replay as R

    truth = R.line_truth(seed=285, start=START, days=DAYS)
    api = ApiHarness()
    S["api"] = api
    try:
        day = 24 * 60
        chaos = R.Chaos(network_down_at_min=day * 9.5, network_down_minutes=90, lost_answer_at_min=day * 17.3,
                        restart_at_min=day * 23.6)
        res, cid, mid = R.play(api, truth, S["map_items"], "Filler", tmp_path / "edge", chaos, flush_minutes=30)
    except BaseException:
        api.close()
        raise

    class Ch:
        pass
    ch = Ch()
    ch.cid, ch.machine_id = cid, mid
    S.update(cid=cid, machine_id=mid, truth=truth, replay=res)

    h.no_loss("samples the PLC published against samples the API accepted", res.produced, res.accepted)
    h.no_loss("samples the PLC published against distinct samples the API holds", res.produced, res.stored)
    h.expect(res.sent == res.produced, f"the collector says it delivered {res.sent} samples but the PLC published {res.produced}.")
    h.expect(res.buffered_left == 0, f"{res.buffered_left} samples are still on the collector's disk after the network came back.")
    h.expect(res.lost_answers == 1 and res.restarts == 2 and res.duplicates > 0,
             "the chaos did not happen as scripted (one lost answer re-sent, one restart): "
             f"{res.lost_answers} lost answers, {res.restarts} restarts, {res.duplicates} re-sent samples recognised.")
    h.expect(res.late > 0, "the 90 minute outage was backfilled, but no batch was marked late (backfill must be flagged, not hidden).")
    h.expect(res.edge_health.get("evicted") == 0 and not res.edge_health.get("warnings"),
             f"the edge reported a problem it should not have: {res.edge_health.get('warnings')}, evicted {res.edge_health.get('evicted')}.")
    h.expect({"samples_per_minute", "lag_seconds", "buffer_depth"} <= set(res.edge_health) and "edge" in res.health,
             "the edge's health (samples per minute, lag, buffer depth) did not reach the data health page.")

    splits: list = []
    stored = stored_stops(api, ch, splits)
    h.expect(not splits, f"{len(splits)} stop(s) were stored in two pieces with minutes missing between them: "
                         f"{splits[0] if splits else ''}")
    c = check_stops("stops", true_stops(truth), stored, gaps=[], tol_s=5.0)
    h.expect(c.ok, f"the stops the API stored differ from the stops that happened: {c.detail}")
    t_av = availability([(s.start, s.end) for s in truth.stops], truth.start, truth.end, [])
    s_av = availability([(s.start, s.end) for s in stored], truth.start, truth.end, [])
    h.agree("availability over 30 days (%)", t_av * 100, s_av * 100, a_name="the simulated line", b_name="the API")
    runs = api.runs(cid, mid)
    for label, want, got in (("good count", truth.totals["good"], sum(r.good for r in runs)),
                             ("reject count", truth.totals["reject"], sum(r.scrap for r in runs))):
        cc = check_count(label, want, got)
        h.numbers.append({"what": f"{label} over 30 days", "the simulated line": want, "the API": got, "agree": cc.ok})
        h.expect(cc.ok, f"the {label} the API stored is not what the line made: {cc.detail}")
    h.note(f"{res.produced:,} samples in {res.batches} batches, {res.late:,} backfilled late after a 90 minute outage; one lost answer "
           f"re-sent and recognised ({res.duplicates} samples), two restarts; all {len(truth.stops)} stops and every count agree")


# ---- 6 live numbers ------------------------------------------------------------------------------------------------------

def hop_live_numbers(h, S: dict) -> None:
    """Brief 284 says live OEE of a closed shift equals the end-of-shift OEE. Rehearse it on what the API stored from the
    30-day stream: the first 8 hours of stored runs, their stops, through rules.live_kpi and through rules.kpi.oee."""
    from datetime import timedelta

    from plantsim.checks import stored_stops
    from rules.kpi import Period, Stop, oee
    from rules.live_kpi import MachineLive, StateSpan, live_line_oee, reconcile_counts

    api, truth = S["api"], S["truth"]

    class Ch:
        pass
    ch = Ch()
    ch.cid, ch.machine_id = S["cid"], S["machine_id"]
    runs = sorted(api.runs(S["cid"], S["machine_id"]), key=lambda r: r.started_at)
    h.expect(bool(runs), "the API holds no production runs from the 30-day stream, so there is no shift to compare.")
    start = runs[0].started_at
    shift = [r for r in runs if r.ended_at <= start + timedelta(hours=8)]
    end = shift[-1].ended_at
    good, scrap = sum(r.good for r in shift), sum(r.scrap for r in shift)
    ideal = shift[0].ideal_cycle_seconds
    stops = [(max(st.start, start), min(st.end, end), st.reason_code) for st in stored_stops(api, ch)
             if st.end > start and st.start < end]
    mid = str(S["machine_id"])
    spans = [StateSpan(machine_id=mid, state="stopped", start=a, end=b, reason_code=rc) for a, b, rc in stops]
    live = live_line_oee("pilot-line", [MachineLive(mid, spans=spans, good=good, scrap=scrap, ideal_cycle_seconds=ideal)],
                         shift_start=start, shift_end=end, as_of=end + timedelta(minutes=3), good=good, scrap=scrap,
                         ideal_cycle_seconds=ideal)
    daily = oee([Period(line_id="pilot-line", machine_id=None, shift="A", start=start, end=end, good=good, scrap=scrap,
                        ideal_cycle_seconds=ideal)],
                [Stop(line_id="pilot-line", machine_id=mid, start=a, end=b, planned=False, reason_code=rc, reason_text=None,
                      ref="state:stopped") for a, b, rc in stops], "pilot-line",
                normal_period_minutes=(end - start).total_seconds() / 60)
    h.expect(live.closed, "the shift is over but live OEE still says it is open.")
    h.agree("OEE of the first closed shift (%)", daily.oee * 100, live.oee.oee * 100, a_name="end of shift", b_name="live")
    h.expect(live.oee.model_dump() == daily.model_dump(),
             "live OEE of a closed shift is not identical to the end-of-shift OEE (284 says they must be equal).")
    t_good = truth.counts_at(end)[0] - truth.counts_at(start)[0]
    rec = reconcile_counts(live_count=good, plc_count=t_good, machine="Filler")
    h.numbers.append({"what": "good count in the first shift", "the simulated line": t_good, "the API": good,
                      "agree": abs(t_good - good) <= max(1, int(0.001 * t_good))})
    h.note(f"first shift {start:%H:%M}-{end:%H:%M} UTC: {len(stops)} stops, live OEE {live.oee.oee:.1%} equals end-of-shift; "
           f"count check against the PLC: {'agrees' if rec.ok else f'off by {rec.difference}'}")


# ---- 7 weekly review and pilot scorecard ---------------------------------------------------------------------------------

def stored_rows(S: dict):
    api, cid = S["api"], S["cid"]
    tag = f"conn:{cid}"
    return [r for r in api.kpi_store.runs if r.source_file == tag], [e for e in api.kpi_store.events if e.source_file == tag]


def hop_proof(h, S: dict) -> None:
    from plantsim.checks import stored_stops
    from rules import weekly_review as wr
    from rules.impact import ImpactStop
    from rules.pilot_scorecard import BaselineLock, LineInput, build_scorecard

    import replay as R

    runs, events = stored_rows(S)
    periods, stops = wr.periods_from(runs), wr.stops_from(events)
    weeks = [wr.week_for_monday(GO_LIVE + timedelta(days=7 * i), "UTC") for i in range(4)]

    class Ch:
        cid, machine_id = S["cid"], S["machine_id"]
    stored = stored_stops(S["api"], Ch())
    S["review"] = {}
    for i, w in enumerate(weeks, 1):
        rep = wr.build(line_id=str(S["api"].line_id), line_name="Packaging line 1", week=w, periods=periods, stops=stops, fixes=[],
                       teams=[], projects=[], book_changes=[], sample=True)
        h.expect(rep["sample"] is True and rep["trust"], f"week {i} of the weekly review is not labelled as sample data.")
        h.expect({k["key"] for k in rep["kpis"]} >= {"availability", "performance", "quality", "oee"},
                 f"week {i} of the weekly review is missing one of the four KPIs.")
        h.expect(rep["has_counts"] and rep["stops"] > 0, f"week {i} of the weekly review shows no counts or no stops.")
        S["review"][i] = {"report": rep, "kpis": wr.week_kpis(periods, stops, w), "week": w}
    h.note("weekly review built for 4 weeks, each KPI with its source and the sample label")

    # a baseline: 28 days of the line's own stop history before go-live, locked the evening before (sample, imported)
    base_start = datetime.combine(GO_LIVE - timedelta(days=BASELINE_DAYS), datetime.min.time(), UTC) + timedelta(seconds=20)
    base = R.line_truth(seed=11, start=base_start, days=BASELINE_DAYS, mean_run_minutes=18.0)
    imp = lambda ss, who: [ImpactStop(s.start, s.end, who, s.reason_code, f"{who}:{s.start.isoformat()}") for s in ss]  # noqa: E731
    lock = BaselineLock(GO_LIVE - timedelta(days=BASELINE_DAYS), GO_LIVE - timedelta(days=1),
                        datetime.combine(GO_LIVE - timedelta(days=1), datetime.min.time(), UTC) + timedelta(hours=18),
                        "Sample plant manager")
    pilot_stops = [ImpactStop(s.start, s.end, "Filler", s.reason_code, f"stored:{s.start.isoformat()}") for s in stored]
    line = LineInput(line_id=S["cid"], name="Packaging line 1", stops=imp(base.stops, "Filler") + pilot_stops)
    card = build_scorecard([line], lock, GO_LIVE, AS_OF).lines[0]
    h.expect(card.status == "ok", f"the pilot scorecard cannot compare yet: {card.message}")
    h.expect(len(card.weeks) == 4, f"the scorecard scored {len(card.weeks)} weeks of a 30 day pilot; 4 are complete.")
    h.expect(card.recovered_minutes is not None and card.recovered_minutes > 0,
             "the pilot ran with fewer stop minutes than the baseline, but the scorecard shows no minutes recovered.")
    h.expect(bool(card.explanation) and bool(card.confidence_words), "the scorecard has no plain-words explanation or confidence statement.")
    S.update(card=card, baseline=base, pilot_stops=pilot_stops)
    h.note(f"baseline of {BASELINE_DAYS} days locked before go-live ({card.baseline_stops} stops); "
           f"{card.clean_weeks} clean and {card.flagged_weeks} flagged weeks; "
           f"{card.recovered_minutes:,.1f} minutes recovered; confidence: {card.confidence}")


# ---- 8 numbers agree ---------------------------------------------------------------------------------------------------------

def hop_agree(h, S: dict) -> None:
    from rules import shift

    truth, card, api = S["truth"], S["card"], S["api"]
    UTCZ = UTC

    def truth_stop_minutes(a: datetime, b: datetime) -> float:
        return sum((min(s.end, b) - max(s.start, a)).total_seconds() for s in truth.stops if s.end > a and s.start < b) / 60

    def api_line_kpis(end: datetime, days: int) -> dict:
        r = api.engineer.get(f"/lines/{api.line_id}/kpis", params={"days": days, "end": end.isoformat().replace("+00:00", "Z")})
        h.expect(r.status_code == 200, f"the API's line KPI page answered {r.status_code} for the week ending {end:%d %b}.")
        return r.json()["current"]

    parts = {"minutes": 0.0, "down": 0.0}
    for i, rv in S["review"].items():
        w = rv["week"]
        a, b = w.start.astimezone(UTCZ), w.end.astimezone(UTCZ)
        total = (b - a).total_seconds() / 60
        down_truth = truth_stop_minutes(a, b)
        k = rv["kpis"]
        api_cur = api_line_kpis(b, 7)
        label = f"week {i}"
        h.agree(f"{label} unplanned minutes", down_truth, k["unplanned_minutes"], digits=0, a_name="the simulated line", b_name="the weekly review")
        h.agree(f"{label} availability (%)", (1 - down_truth / total) * 100, k["availability"] * 100,
                a_name="the simulated line", b_name="the weekly review")
        h.agree(f"{label} availability (%)", k["availability"] * 100, api_cur["availability"] * 100,
                a_name="the weekly review", b_name="the API's line page")
        h.agree(f"{label} OEE (%)", k["oee"] * 100, api_cur["oee"] * 100, a_name="the weekly review", b_name="the API's line page")
        report_oee = next(x for x in rv["report"]["kpis"] if x["key"] == "oee")["value"]
        h.agree(f"{label} OEE (%)", k["oee"] * 100, report_oee * 100, a_name="the week's KPIs", b_name="the review page")
        parts["minutes"] += total
        parts["down"] += k["unplanned_minutes"]

        # the scorecard counts a stop in the week it started; the review counts the minutes that fell in the week
        row = card.weeks[i - 1]
        spill_out = sum((s.end - b).total_seconds() / 60 for s in truth.stops if a <= s.start < b < s.end)
        spill_in = sum((min(s.end, b) - a).total_seconds() / 60 for s in truth.stops if s.start < a < s.end)
        h.agree(f"{label} stop minutes, scorecard against weekly review plus the stops that cross Monday",
                row.minutes, k["unplanned_minutes"] + spill_out - spill_in, digits=0,
                a_name="the scorecard", b_name="the weekly review")

    # a roll-up is the formula over summed parts, never an average of percentages
    combined = api_line_kpis(S["review"][4]["week"].end.astimezone(UTCZ), 28)
    h.agree("availability over the 4 weeks (%)", (1 - parts["down"] / parts["minutes"]) * 100, combined["availability"] * 100,
            a_name="the formula over summed minutes", b_name="the API for 28 days")
    rollup = shift.rollup  # the rule every page uses
    h.expect(callable(rollup), "rules.shift.rollup is missing.")
    h.agree("minutes recovered over the clean weeks", sum(w.recovered_minutes for w in card.weeks if w.clean), card.recovered_minutes, digits=1,
            a_name="the weeks added up", b_name="the scorecard headline")
    h.note("every week agrees between the simulated line, the rules, the API and the scorecard; the roll-up is the formula over summed parts")


# ---- 9 sign-off and the case study ---------------------------------------------------------------------------------------

def hop_signoff(h, S: dict, out: Path) -> None:
    from rules.pilot_scorecard import SignOff, SignOffError, approved_snapshots, record, verify_audit

    from reports import render_case_study_docx, render_case_study_pdf, render_loi_pack_pdf

    card = S["card"]
    at = datetime(2027, 3, 3, 9, tzinfo=UTC)
    try:
        record(SignOff(), card, "approve", by="Sample Manager", role="Plant manager", at=at, seen_digest="not-what-was-shown")
        raise HopFailure("a sign-off went through for numbers other than the ones the plant manager was shown.")
    except SignOffError:
        h.note("an approval of numbers that moved since they were shown is refused")
    state = record(SignOff(), card, "approve", by="Sample Manager", role="Plant manager", at=at, seen_digest=card.digest)
    h.expect(verify_audit(state.audit), "the sign-off audit trail does not verify (its hash chain is broken).")
    snaps = [s.model_dump(mode="json") for s in approved_snapshots(state)]
    h.expect(len(snaps) == 1 and snaps[0]["recovered_minutes"] == card.recovered_minutes,
             "the approved snapshot is not the number the plant manager approved.")
    S["signoff_at"] = at

    docx = zipfile.ZipFile(io.BytesIO(render_case_study_docx(snaps, plant_name="Sample Plant"))).read("word/document.xml").decode()
    h.expect("Sample Plant" not in docx and "A pilot plant" in docx, "the case-study draft names the plant, but anonymous is the default.")
    h.expect(f"{card.recovered_minutes:,.1f} minutes recovered" in docx, "the case-study draft does not carry the approved number.")
    pdf = render_case_study_pdf(snaps)
    loi = render_loi_pack_pdf(plant_name="Sample Plant", lines=[card.name])
    h.expect(pdf.startswith(b"%PDF") and loi.startswith(b"%PDF"), "the case-study PDF or the LOI pack did not render.")
    disputed = record(SignOff(), card, "dispute", by="Sample Manager", role="Plant manager", at=at, comment="Week 3 had a rebuild")
    h.expect(approved_snapshots(disputed) == [], "a disputed line still gave the case study numbers.")
    out.mkdir(parents=True, exist_ok=True)
    (out / "case-study-draft-SAMPLE.docx").write_bytes(render_case_study_docx(snaps, plant_name="Sample Plant"))
    (out / "case-study-draft-SAMPLE.pdf").write_bytes(pdf)
    h.note("approved with an audit trail that verifies; case-study draft (anonymous), PDF and LOI pack built from approved numbers only")


# ---- 10 IT self-check -------------------------------------------------------------------------------------------------------

def hop_it_check(h, S: dict, monkeypatch) -> None:
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        raise HopSkipped("no database on this machine (STORE_TEST_DATABASE_URL is not set): the self-check reads the real catalog, "
                         "so it only runs where a Postgres server is given, as in CI.")
    from compliance_harness import make_tenants, migrated_engine

    from api.routes import it_self_check
    from store import audit
    import store
    from store.session import tenant_session   # the real one: the hop 7 harness patches store.tenant_session with a fake

    monkeypatch.setattr(store, "tenant_session", tenant_session)   # and the self-check route reads it through store
    from v3_harness import make_client, principal

    eng = migrated_engine()
    try:
        (tid, uid), = make_tenants(eng, ["Pilot dry run"])
        with tenant_session(eng, tid, uid) as s:                       # the sign-off is one entry in the audit trail
            audit.record(s, "pilot.signoff.approved", source="app", detail={"line": S["card"].name, "digest": S["card"].digest})
        for mod in ("api.db.get_engine", "api.routes.it_self_check.get_engine"):
            monkeypatch.setattr(mod, lambda: eng)
        now = datetime.now(UTC)
        monkeypatch.setenv("BACKUP_LAST_OK", (now - timedelta(hours=2)).isoformat())
        c, who = make_client(it_self_check.router)
        who.current = principal(tenant=tid, user=uid)
        r = c.get("/security/self-check", headers={"x-forwarded-proto": "https"})
        h.expect(r.status_code == 200, f"the IT self-check page answered {r.status_code}.")
        body = r.json()
        by = {x["key"]: x for x in body["checks"]}
        red = {k: f"{v['status']}: {v['detail']}" for k, v in by.items() if v["status"] != "ok"}
        h.expect(body["overall"] == "ok" and not red, "the IT self-check is not green: " + "; ".join(f"{k} is {v}" for k, v in red.items()))
        h.note("TLS, row-level security, audit trail, backups and outbound-only collector all green on a migrated database")
    finally:
        eng.dispose()
