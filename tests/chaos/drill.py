"""Bad-day drills (brief 305): break one thing under a live simulated line, then prove nothing was lost.

    python tests/chaos/drill.py run api_restart        # needs Docker; see docs/runbooks/bad-days.md
    python tests/chaos/drill.py summary DIR            # one table from several drills' result files

Each drill: start the stack, stream, break it, detect, restore, time the recovery, stop the plant, drain, count every
reading against the plant's truth file. Results go to tests/chaos/out/<drill>.json and the job summary. Exit 1 on a
failed check. Everything is SIMULATED and local; nothing here talks to a plant system.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [str(HERE), str(REPO / "scripts"), str(REPO / "tests" / "stack"), str(REPO / "ops" / "synthetic")]

import httpx  # noqa: E402

import core  # noqa: E402

OUT = HERE / "out"
CTL = OUT / "ctl"
API = "http://localhost:8000"
WEB = "http://localhost:3000"
DB = "postgresql://postgres:chaos-local-only@localhost:5432/chaos"
ADDRESS = "ns=2;s=Filler3.GoodCount"
FORBIDDEN = ("Application error", "Unhandled Runtime Error", "Internal Server Error", "Traceback", "TypeError",
             "Failed to fetch", "ECONNREFUSED", "[object Object]")


def log(msg: str) -> None:
    print(f"{datetime.now(timezone.utc):%H:%M:%S} {msg}", flush=True)


def now() -> datetime:
    return datetime.now(timezone.utc)


def wait_for(what: str, probe: Callable[[], Any], timeout: float, every: float = 2.0) -> Optional[float]:
    """Seconds until ``probe`` is truthy, or None. An exception counts as not yet: the thing under test is broken."""
    start, last = time.monotonic(), None
    while True:
        try:
            if probe():
                took = time.monotonic() - start
                log(f"{what}: after {took:.0f} s")
                return took
        except Exception as e:  # noqa: BLE001
            last = f"{type(e).__name__}: {e}"
        if time.monotonic() - start > timeout:
            log(f"{what}: NOT within {timeout:.0f} s" + (f" (last error {last})" if last else ""))
            return None
        time.sleep(every)


class Stack:
    """The drill stack and the levers the drills pull."""

    def __init__(self) -> None:
        self.secret = secrets.token_hex(32)
        self.env = {**os.environ, "CHAOS_JWT_SECRET": self.secret}
        self.info: dict = {}
        self.source_options: dict = {}     # extra OpcuaSource arguments for the collector

    # ---- docker ---------------------------------------------------------------------------------------

    def compose(self, *args: str, check: bool = True) -> str:
        r = subprocess.run(["docker", "compose", "-f", str(HERE / "docker-compose.yml"), *args], env=self.env,
                           capture_output=True, text=True)
        if check and r.returncode != 0:
            raise RuntimeError(f"docker compose {' '.join(args)} failed: {r.stderr[-2000:]}")
        return r.stdout

    def kill(self, service: str) -> None:
        log(f"kill -9 {service}")
        self.compose("kill", "-s", "KILL", service)

    def stop(self, service: str) -> None:
        log(f"stop {service}")
        self.compose("stop", service)

    def start(self, service: str) -> None:
        log(f"start {service}")
        self.compose("start", service)

    def uplink(self, up: bool) -> None:
        cid = self.compose("ps", "-a", "-q", "collector").strip()
        log("network restored" if up else "network dropped (plant PC -> API)")
        subprocess.run(["docker", "network", "connect" if up else "disconnect", "chaos_uplink", cid], check=True,
                       capture_output=True)

    def clock(self, offset: str) -> None:
        log(f"plant PC clock {offset}")
        core.set_clock(CTL / "faketime", offset)

    def fill_disk(self, fraction: float) -> float:
        """Grow a filler file on the collector's own state disk until it is ``fraction`` full. Returns what df says."""
        script = ("import os,shutil; u=shutil.disk_usage('/state'); "
                  f"n=int(u.total*{fraction})-u.used; f=open('/state/filler','wb'); "
                  "os.posix_fallocate(f.fileno(),0,max(1,n)); v=shutil.disk_usage('/state'); "
                  "print(v.used/v.total, v.total)")
        got, total = self.compose("exec", "-T", "collector", "python", "-c", script).split()
        log(f"collector disk ({int(total) / 1e6:.0f} MB) is {float(got):.0%} full")
        if int(total) > 1e9:
            raise RuntimeError("/state is not a small disk of its own; see chaos.yml (refusing to fill the host disk)")
        return float(got)

    def free_disk(self) -> None:
        self.compose("exec", "-T", "collector", "rm", "-f", "/state/filler", check=False)

    def running(self, service: str) -> bool:
        return service in self.compose("ps", "--services", "--status", "running").split()

    # ---- API ------------------------------------------------------------------------------------------

    def token(self) -> str:
        from fake_auth import sign_hs256

        claims = {"sub": self.info["user_id"], "aud": "authenticated", "exp": int(time.time()) + 3600,
                  "email": "demo.owner@lakeside-bottling.example",
                  "app_metadata": {"tenant_id": self.info["tenant_id"],
                                   "scopes": ["admin", "plant:read", "plant:write", "ingest:write"]}}
        return sign_hs256(claims, self.secret)

    def api(self, method: str, path: str, body: Optional[dict] = None) -> Any:
        r = httpx.request(method, API + path, json=body, headers={"Authorization": f"Bearer {self.token()}"}, timeout=20)
        if r.status_code >= 300:
            raise RuntimeError(f"{method} {path}: HTTP {r.status_code} {r.text[:300]}")
        return r.json()

    def alerts(self) -> list[str]:
        return [a["kind"] for a in self.api("GET", "/admin/ops")["alerts"]]

    def public_status(self) -> str:
        r = httpx.get(f"{API}/public/status/{self.info['tenant_id']}", timeout=10)
        r.raise_for_status()
        return r.json()["status"]

    # ---- truth and storage ----------------------------------------------------------------------------

    def truth(self) -> list[tuple[int, datetime]]:
        out = []
        for line in (CTL / "truth.jsonl").read_text(encoding="utf-8").splitlines():
            try:
                d = json.loads(line)
            except ValueError:
                continue                       # the line being written right now
            out.append((d["k"], datetime.fromisoformat(d["ts"])))
        since = self.info.get("since")          # the drill starts at the first reading the collector delivered
        return [(k, ts) for k, ts in out if since is None or ts >= since]

    def stored(self) -> list[tuple[int, datetime]]:
        import psycopg

        with psycopg.connect(DB, connect_timeout=5) as c:   # read only
            rows = c.execute("select value_num, ts from connection_signal_all where connection_id = %s and address = %s "
                             "order by ts", (self.info["connection_id"], ADDRESS)).fetchall()
        return [(int(v), ts) for v, ts in rows]

    def gaps(self) -> list[tuple[datetime, datetime]]:
        """The stretches the product itself recorded as not read."""
        import psycopg

        with psycopg.connect(DB, connect_timeout=5) as c:   # read only
            return [(a, b) for a, b in c.execute("select started_at, ended_at from connection_gap where "
                                                 "connection_id = %s order by started_at",
                                                 (self.info["connection_id"],)).fetchall()]

    def kpi_rows_inside(self, start: datetime, end: datetime) -> int:
        """KPI rows (running or stopped time) that reach into (start, end)."""
        import psycopg

        with psycopg.connect(DB, connect_timeout=5) as c:   # read only
            return sum(c.execute(f"select count(*) from {table} where connection_id = %s and ended_at > %s "
                                 "and started_at < %s", (self.info["connection_id"], start, end)).fetchone()[0]
                       for table in ("production_run", "downtime_event"))

    def plant_link(self, up: bool) -> None:
        cid = self.compose("ps", "-a", "-q", "collector").strip()
        log("PLC link restored" if up else "PLC link cut (PLC <-> plant PC)")
        subprocess.run(["docker", "network", "connect" if up else "disconnect", "chaos_plant", cid], check=True,
                       capture_output=True)

    def caught_up(self, since: Optional[datetime] = None, booted: bool = False) -> bool:
        """The API answers the line's KPIs and holds everything published up to 20 s ago (after ``since``)."""
        self.api("GET", f"/lines/{self.info['line_id']}/kpis")
        cut = now() - timedelta(seconds=20)
        if since is None:                       # baseline: nothing missing at all, and still arriving
            truth, stored = self.truth(), self.stored()
            have = {k for k, _ in stored}
            return all(k in have for k, ts in truth if ts <= cut) and any(
                ts > cut - timedelta(seconds=20) for _, ts in stored)
        return core.caught_up(self.truth(), self.stored(), cut, since, booted)

    # ---- what the plant sees --------------------------------------------------------------------------

    def page_words(self) -> str:
        """The plant's status page as a person sees it."""
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch()
            try:
                page = browser.new_page()
                page.goto(f"{WEB}/trust/status/{self.info['tenant_id']}", timeout=30_000)
                # only the status card's own box: the app shell around it has live regions and menus of its own
                box = page.locator("h1", has_text="Live data status").locator("..")
                # with the API down the card stays on "Loading" for up to 2 min while the app's banner says why
                banner = page.locator("[data-server-waking]")
                settled = box.locator("[role=status], [role=alert]").filter(has_not_text="Loading")
                settled.or_(banner).first.wait_for(timeout=45_000)
                return " ".join(" ".join([box.inner_text(), *banner.all_inner_texts()]).split())
            finally:
                browser.close()

    # ---- setup ----------------------------------------------------------------------------------------

    def up(self) -> None:
        import seed_demo
        import stack as real_stack

        shutil.rmtree(CTL, ignore_errors=True)
        CTL.mkdir(parents=True)
        (OUT / "state").mkdir(exist_ok=True)
        (CTL / "faketime").write_text("+0\n")
        log("starting database")
        self.compose("up", "-d", "--build", "--wait", "postgres", "redis")
        url = DB.replace("postgresql://", "postgresql+psycopg://")
        real_stack.migrate(DB)
        ids = real_stack.seed(url)
        self.info = {"tenant_id": ids["tenant_id"], "user_id": str(seed_demo.DEMO_USER_ID)}
        log("building and starting API, web and the simulated PLC")
        self.compose("up", "-d", "--build", "api", "web", "plantsim")
        for what, url_ in (("api", f"{API}/health"), ("web", f"{WEB}/login")):
            if wait_for(f"{what} up", lambda u=url_: httpx.get(u, timeout=5).status_code < 500, 180) is None:
                raise RuntimeError(f"{what} did not start")

    def configure(self, opcua: str = "opc.tcp://plantsim:4840/plantsim/", api_from_plant: str = "http://api:8000") -> None:
        """What a person does in the connection wizard, then start the plant PC."""
        plant = self.api("POST", "/plants", {"name": "Chaos plant (sample data)"})
        line = self.api("POST", f"/plants/{plant['id']}/lines", {"name": "Line 1 (simulated)"})["id"]
        machine = self.api("POST", f"/lines/{line}/machines", {"name": "Filler (simulated)"})["id"]
        cid = self.api("POST", "/connections", {"line_id": line, "kind": "opcua",
                                                "endpoint_label": "Simulated PLC"})["id"]
        key = self.api("POST", "/api-keys", {"name": "chaos collector", "scopes": ["ingest:write"], "line_ids": [line]})["key"]
        self.info.update(line_id=line, machine_id=machine, connection_id=cid)
        (CTL / "edge.json").write_text(json.dumps({"api_url": api_from_plant, "api_key": key, "connection_id": cid,
                                                   "opcua": opcua, "source": self.source_options}), encoding="utf-8")
        self.start_collector()
        if wait_for("collector browsed the PLC", lambda: self.api("GET", f"/connections/{cid}/browse")["items"], 90) is None:
            raise RuntimeError("the collector never reported its browse")
        self.api("PUT", f"/connections/{cid}/map", {"items": [
            {"address": ADDRESS, "machine_id": machine, "role": "good_count", "params": {"ideal_cycle_seconds": 0.2}},
            {"address": "ns=2;s=Filler3.State", "machine_id": machine, "role": "run_state",
             "params": {"running": [1], "stopped": [0]}}]})
        self.api("POST", f"/connections/{cid}/status", {"on": True})

    def start_collector(self) -> None:
        self.compose("up", "-d", "--no-deps", "collector")

    def logs(self) -> None:
        try:
            (OUT / "stack.log").write_text(self.compose("logs", "--no-color", "--tail", "3000", check=False), encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            log(f"no logs: {e}")

    def diagnose(self) -> None:
        """Save the evidence now, the run may be cut off before it ends: the collector's thread stacks, tasks and
        counters (dump.py), then every service's log."""
        for sig in ("SIGUSR2", "SIGUSR1"):
            self.compose("kill", "-s", sig, "collector", check=False)
            time.sleep(3)
        try:
            print((CTL / "diag.txt").read_text(encoding="utf-8", errors="replace")[-12000:], flush=True)
        except OSError as e:
            log(f"no collector dump: {e}")
        self.logs()

    def down(self) -> None:
        self.compose("down", "-v", "--remove-orphans", check=False)


class OutsideChecker:
    """ops/synthetic/checker.py, the alert that works while our API is down. Only its sign-in is stood in for."""

    def __init__(self, stack: Stack) -> None:
        import checker

        self.checker, self.stack, self.state, self.sent = checker, stack, {}, []
        self.cfg = checker.Config(api_url=API, auth_url="http://auth.invalid", line_id=stack.info["line_id"])
        first = self._run()
        self.watched = {r.name for r in first if r.ok}          # checks that pass on a good day
        if not {"Connections: data is fresh", "Plants and lines: data is fresh"} <= self.watched:
            raise RuntimeError(f"the outside checker does not pass at baseline: {[(r.name, r.detail) for r in first]}")

    def _run(self) -> list:
        def http(method, url, headers, body):
            if url.startswith(self.cfg.auth_url):
                return 200, {"access_token": self.stack.token()}
            return self.checker.urllib_http(method, url, headers, body)

        return self.checker.run_once(self.cfg, http)

    def cycle(self) -> Optional[str]:
        """One run; the subject of the alert e-mail it would send now, or None."""
        results = [r for r in self._run() if r.name in self.watched]
        msg = self.checker.decide_alert(results, self.state, now())
        if msg:
            self.sent.append(msg[0])
            log(f"outside checker alert: {msg[0]}")
        return msg[0] if msg else None


# ---- the drills ------------------------------------------------------------------------------------------

def plain_words(s: Stack, r: core.DrillResult, when: str, expect: Optional[str] = None) -> None:
    try:
        text = s.page_words()
    except Exception as e:  # noqa: BLE001
        r.check(core.WORDS, False, f"{when}: the status page did not render ({type(e).__name__})")
        return
    bad = [w for w in FORBIDDEN if w in text]
    ok = "Live data status" in text and not bad and (expect is None or expect in text)
    r.check(core.WORDS, ok, f"{when}: \"{text[:240]}\"" + (f" (found {bad})" if bad else ""))


#: The limit is 2 min; waiting longer only tells late from never. Short enough that the job still saves its logs.
RECOVER_WAIT_S = 420


def settle_recovery(s: Stack, r: core.DrillResult, since: Optional[datetime] = None, booted: bool = False) -> None:
    r.recover_s = wait_for("live numbers back", lambda: s.caught_up(since, booted), RECOVER_WAIT_S, every=5)
    if r.recover_s is None:                  # say what is missing, so a rare failure can be explained afterwards
        have, truth = {k: ts for k, ts in s.stored()}, s.truth()
        gone = [(k, ts) for k, ts in truth if (since is None or ts > since) and k not in have]
        log(f"stored up to {max(have.values(), default=None)}; {len(gone)} readings since {since} not stored, "
            f"first {gone[:3]}, last {gone[-1:]}")
        s.diagnose()
    r.check(core.RECOVER, r.recover_s is not None and r.recover_s <= core.RECOVER_LIMIT_S,
            "never" if r.recover_s is None else core.duration(r.recover_s))


def server_outage(s: Stack, r: core.DrillResult, service: str, take_down: Callable[[str], None]) -> None:
    checker = OutsideChecker(s)
    broke = time.monotonic()
    take_down(service)
    if wait_for("outside checker alerted", checker.cycle, 60, every=5) is not None:
        r.detect_s = time.monotonic() - broke
    plain_words(s, r, "while it was down")
    time.sleep(max(0, 90 - (time.monotonic() - broke)))       # long enough for the collector to hit its back-off
    restored = now()
    s.start(service)
    settle_recovery(s, r, restored)
    cleared = wait_for("outside checker recovered", lambda: "recovered" in (checker.cycle() or ""), 180, every=5)
    r.check(core.ALERT, r.detect_s is not None and cleared is not None,
            f"outside checker (ops/synthetic) sent {checker.sent or 'nothing'}")
    r.notes.append("The in-app ops alerts (brief 291) live inside the API, so they cannot fire while it cannot serve; "
                   "the outside checker is the detector for this drill.")
    # "degraded" is right while the outage is still spending the error budget (brief 291), so either word will do
    wait_for("status page has a heartbeat again", lambda: s.public_status() in ("up", "degraded"), 120)
    plain_words(s, r, "after recovery", "Live data is flowing")
    r.notes.append(f"In-app ops alerts firing after recovery: {', '.join(s.alerts()) or 'none'}.")


def api_restart(s: Stack, r: core.DrillResult) -> None:
    server_outage(s, r, "api", s.kill)


def postgres_restart(s: Stack, r: core.DrillResult) -> None:
    server_outage(s, r, "postgres", s.stop)


def site_silent_clears(s: Stack, r: core.DrillResult, detected: Optional[float], page_down: bool) -> None:
    cleared = wait_for("site_silent cleared", lambda: "site_silent" not in s.alerts(), 150)
    r.check(core.ALERT, detected is not None and cleared is not None and page_down,
            f"site_silent {'fired' if detected is not None else 'did not fire'}, "
            f"{'cleared' if cleared is not None else 'did not clear'}")
    plain_words(s, r, "after recovery", "Live data is flowing normally.")


def network_drop(s: Stack, r: core.DrillResult) -> None:
    broke = time.monotonic()
    s.uplink(False)
    r.detect_s = wait_for("site_silent raised", lambda: "site_silent" in s.alerts(), 420, every=5)
    plain_words(s, r, "while cut off", "Live data is not arriving.")
    page_down = r.checks[-1].ok
    time.sleep(max(0, 390 - (time.monotonic() - broke)))
    restored = now()
    s.uplink(True)
    settle_recovery(s, r, restored - timedelta(seconds=390))
    site_silent_clears(s, r, r.detect_s, page_down)
    r.notes.append("The brief's 60 min cut is shortened to 6.5 min of real time (the run must end within 30 min); the "
                   "upload back-off is still climbing at 6.5 min, and after 60 min it would wait longer, not less.")


def power_loss(s: Stack, r: core.DrillResult) -> tuple[datetime, datetime]:
    s.uplink(False)                          # leave something in the disk buffer: it must survive the power cut
    time.sleep(30)
    died = now()
    s.kill("collector")
    s.uplink(True)
    r.detect_s = wait_for("site_silent raised", lambda: "site_silent" in s.alerts(), 420, every=5)
    plain_words(s, r, "while powered off", "Live data is not arriving.")
    page_down = r.checks[-1].ok
    restored = now()
    s.start("collector")
    settle_recovery(s, r, restored, booted=True)
    site_silent_clears(s, r, r.detect_s, page_down)
    back = min((ts for _, ts in s.stored() if ts > restored), default=now())
    return died - timedelta(seconds=2), back


def disk_full(s: Stack, r: core.DrillResult) -> None:
    broke = time.monotonic()
    filled = s.fill_disk(0.95)
    try:
        s.uplink(False)
        time.sleep(60)                       # the buffer has to grow on the nearly full disk
        s.uplink(True)
        restored = now()
        settle_recovery(s, r, restored - timedelta(seconds=60))
        r.check("collector keeps running", s.running("collector"), f"with the disk {filled:.0%} full")
        seen: list[str] = []
        if wait_for("an alert about the disk", lambda: seen.extend(s.alerts()) or seen, 90, every=5) is not None:
            r.detect_s = time.monotonic() - broke
        r.check(core.ALERT, bool(seen) and "site_silent" not in seen, f"disk {filled:.0%} full, alerts: {seen or 'none'}")
        plain_words(s, r, "with the disk nearly full", "Live data is flowing normally.")
    finally:
        s.free_disk()


def clock_skew(s: Stack, r: core.DrillResult) -> None:
    s.clock("+600s")
    r.detect_s = wait_for("clock_drift raised", lambda: "clock_drift" in s.alerts(), 200, every=5)
    plain_words(s, r, "while the clock is wrong", "something needs attention")
    words = r.checks[-1].ok
    time.sleep(30)
    restored = now()
    s.clock("+0")
    settle_recovery(s, r, restored)
    r.check("collector keeps running", s.running("collector"), "after the clock was moved and moved back")
    cleared = wait_for("clock_drift cleared", lambda: "clock_drift" not in s.alerts(), 200, every=5)
    r.check(core.ALERT, r.detect_s is not None and cleared is not None and words,
            f"clock_drift {'fired' if r.detect_s is not None else 'did not fire'}, "
            f"{'cleared' if cleared is not None else 'did not clear'}")


# ---- the link between the PLC and the plant PC (brief 336) -------------------------------------------------

#: The simulated server forgets a dropped session after this long, so a longer cut needs history or leaves a gap.
PLC_SESSION_S = 40
LONG_CUT_S = 90
SHORT_CUT_S = 10


def cut_plant_link(s: Stack, r: core.DrillResult, seconds: int, *, lossy: bool = False) -> tuple[datetime, datetime]:
    """Cut, wait, restore, wait for live numbers. Returns (cut at, restored at)."""
    broke, cut_at = time.monotonic(), now()
    s.plant_link(False)
    cid = s.info["connection_id"]
    if wait_for("the connection reports down", lambda: s.api("GET", f"/connections/{cid}/health")["status"] == "down",
                seconds, every=2) is not None:
        r.detect_s = time.monotonic() - broke
    time.sleep(max(0, seconds - (time.monotonic() - broke)))
    restored = now()
    s.plant_link(True)
    # Live again; the missed stretch is judged at the end. Without history the back-off's last wait is lost too, so
    # "live" counts from the first reading taken once the link was back.
    settle_recovery(s, r, restored, booted=lossy)
    return cut_at, restored


def plc_drop_history(s: Stack, r: core.DrillResult) -> None:
    cut_plant_link(s, r, LONG_CUT_S)
    r.check(core.GAPS, not s.gaps(), f"the server keeps history, so nothing is a gap: {s.gaps() or 'none recorded'}")


def plc_drop_no_history(s: Stack, r: core.DrillResult) -> None:
    cut_plant_link(s, r, SHORT_CUT_S)
    short = s.gaps()
    r.check("a short cut loses nothing without history", not short,
            f"{SHORT_CUT_S} s cut, the server's queue: {short or 'no gap'}")
    cut_at, restored = cut_plant_link(s, r, LONG_CUT_S, lossy=True)
    wait_for("the gap recorded", s.gaps, 90, every=5)
    gaps = s.gaps()
    early, late = timedelta(seconds=20), timedelta(seconds=90)   # late: the collector's reconnect back-off
    r.check(core.GAPS, bool(gaps) and all(cut_at - early <= a and b <= restored + late for a, b in gaps),
            f"cut {cut_at:%H:%M:%S} to {restored:%H:%M:%S}, recorded "
            f"{[(f'{a:%H:%M:%S}', f'{b:%H:%M:%S}') for a, b in gaps]}")
    time.sleep(10)                                             # the KPI rows are rebuilt when the gap arrives
    inside = sum(s.kpi_rows_inside(a, b) for a, b in gaps)
    r.check("no running or stopped time inside a gap", bool(gaps) and not inside, f"{inside} KPI rows reach into one")


#: Drills that end with stretches nothing could read; for every other drill a recorded gap excuses nothing.
MAY_LEAVE_GAPS = {"plc_drop_no_history"}
#: Environment of the stack and arguments of the collector's source, for drills that need them.
SETTINGS: dict[str, tuple[dict, dict]] = {
    "plc_drop_history": ({"CHAOS_PLC_HISTORY": "1"}, {"session_timeout_s": PLC_SESSION_S}),
    "plc_drop_no_history": ({}, {"session_timeout_s": PLC_SESSION_S}),
}

DRILLS: dict[str, tuple[str, Callable]] = {
    "api_restart": ("API killed mid-ingest", api_restart),
    "postgres_restart": ("Postgres restarted", postgres_restart),
    "power_loss": ("Plant PC lost power", power_loss),
    "network_drop": ("Network cut, then restored", network_drop),
    "disk_full": ("Plant PC disk 95% full", disk_full),
    "clock_skew": ("Plant PC clock 10 min off", clock_skew),
    "plc_drop_history": ("PLC link cut, server keeps history", plc_drop_history),
    "plc_drop_no_history": ("PLC link cut, server keeps no history", plc_drop_no_history),
}


def run(name: str, s: Stack) -> core.DrillResult:
    title, drill = DRILLS[name]
    r = core.DrillResult(name, title)
    env, s.source_options = SETTINGS.get(name, ({}, {}))
    s.env.update(env)
    try:
        s.up()
        s.configure()
        if wait_for("first reading stored", s.stored, 180) is None:
            raise RuntimeError("no reading ever arrived")
        s.info["since"] = s.stored()[0][1]     # before this the map was not confirmed yet: nothing was subscribed
        if wait_for("baseline: live numbers flowing", lambda: len(s.stored()) > 100 and s.caught_up(), 180) is None:
            raise RuntimeError("the line never went live")
        wait_for("baseline: heartbeat seen", lambda: s.public_status() == "up", 120)
        off = drill(s, r)
        (CTL / "rate").write_text("0")                                  # end of the shift: now everything must arrive
        time.sleep(2)

        def gaps() -> list:
            return s.gaps() if name in MAY_LEAVE_GAPS else []

        def drained() -> bool:
            have, spans = {k for k, _ in s.stored()}, gaps()
            return all(k in have or (off and off[0] <= ts <= off[1]) or any(a <= ts <= b for a, b in spans)
                       for k, ts in s.truth())

        wait_for("buffer drained", drained, 960 if r.recover_s is not None else 120, every=5)
        c = core.compare(s.truth(), s.stored(), unobserved=off, gaps=gaps())
        r.published, r.lost, r.duplicated = c.published, c.data_lost, len(c.duplicated)
        r.check(core.NO_LOSS, c.exactly_once,
                f"{c.stored} stored of {c.published} published; lost {c.lost[:10]}, duplicated {c.duplicated[:10]}, "
                f"wrong time {c.wrong_time[:10]}, unknown {c.unknown[:10]}"
                + (f"; {len(c.unobserved)} published while the PC was off" if c.unobserved else "")
                + (f"; {len(c.gapped)} inside a recorded gap" if c.gapped else ""))
        if c.unobserved:
            r.notes.append(f"{len(c.unobserved)} readings were published while the PC had no power. Nothing could read "
                           "them: recover them from a historian (runbook). They are not counted as lost.")
    except Exception as e:  # noqa: BLE001 - a broken drill is a failed drill, with a report
        r.check("drill ran to the end", False, f"{type(e).__name__}: {str(e)[:500]}")
    finally:
        s.logs()
    return r


def publish(results: list[core.DrillResult]) -> None:
    md = core.markdown(results)
    print(md)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(md)


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    run_ = sub.add_parser("run")
    run_.add_argument("drill", choices=list(DRILLS))
    run_.add_argument("--keep", action="store_true", help="leave the stack running afterwards")
    summary = sub.add_parser("summary")
    summary.add_argument("folder", type=Path)
    a = ap.parse_args(argv)
    if a.cmd == "summary":
        found = {r.drill: r for r in (core.DrillResult.from_json(p.read_text(encoding="utf-8"))
                                      for p in a.folder.rglob("result-*.json"))}
        results = [found.get(n) or core.DrillResult(n, t, notes=["No result: the job did not finish."])
                   for n, (t, _) in DRILLS.items()]
        publish(results)
        return 1 if any(r.failed for r in results) else 0
    OUT.mkdir(exist_ok=True)
    stack = Stack()
    try:
        result = run(a.drill, stack)
    finally:
        if not a.keep:
            stack.down()
    (OUT / f"result-{a.drill}.json").write_text(result.to_json(), encoding="utf-8")
    publish([result])
    return 1 if result.failed else 0


if __name__ == "__main__":
    sys.exit(main())
