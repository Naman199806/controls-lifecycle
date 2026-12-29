"""The whole pilot, from nothing, on a simulated plant (brief 345).

    python tests/rehearsal/run.py --database-url postgresql://... --out rehearsal-out [--skip-build] [--no-web]

It starts the real stack (sign-in stand-in, API, built web app), a firewall that re-signs HTTPS, the collector and the
simulated plant, does what docs/pilot says by clicking, then compares every number with what the plant did. Exit 0 only
when every step worked and every number is the same or sits inside a shown gap. ``--no-web`` does the same setup through
the API (no browser): the numbers only. SIMULATED throughout; synthetic data; nothing writes to a plant system.
"""
from __future__ import annotations

import argparse
import multiprocessing
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Optional

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [str(HERE), str(REPO / "tests" / "stack"), str(REPO / "scripts"),
                str(REPO / "services" / "collector" / "packaging" / "rig")]

import httpx  # noqa: E402

import clocks  # noqa: E402
import plant as P  # noqa: E402
import reconcile  # noqa: E402
from book import Book, report  # noqa: E402
from collectorpc import CollectorPC, Firewall  # noqa: E402

RUN_PARAMS = {"running": [1], "stopped": [0], "idle": [2], "faulted": [3]}
ROLE_TAGS = (("run_state", "State"), ("good_count", "GoodCount"), ("reject_count", "RejectCount"),
             ("fault_code", "FaultCode"))


def until(what: Any, seconds: float, why: str, every: float = 2.0) -> Any:
    end = time.monotonic() + seconds
    while True:
        got = what()
        if got:
            return got
        if time.monotonic() > end:
            raise AssertionError(f"not within {seconds:.0f} s: {why}")
        time.sleep(every)


class Api:
    """The API as one signed-in person (for setup the browser does not do, and for reading the numbers)."""

    def __init__(self, stack: Any, user_id: str, tenant_id: str, email: str) -> None:
        import stack as stack_module
        from fake_auth import sign_hs256

        now = int(time.time())
        claims = {"sub": user_id, "aud": "authenticated", "role": "authenticated", "email": email, "iat": now,
                  "exp": now + 6 * 3600,
                  "app_metadata": {"tenant_id": tenant_id, "scopes": [*stack_module._owner_scopes(), "admin"]}}
        self.tenant_id = tenant_id
        self.http = httpx.Client(base_url=stack.api, timeout=60.0, limits=httpx.Limits(max_keepalive_connections=0),
                                 headers={"Authorization": f"Bearer {sign_hs256(claims, stack.secret)}"})

    def call(self, method: str, path: str, **kw: Any) -> Any:
        r = self.http.request(method, path, **kw)
        assert r.status_code < 300, f"{method} {path} -> {r.status_code}: {r.text[:500]}"
        return r.json() if r.content else None

    def items(self, path: str) -> list[dict[str, Any]]:
        """A list endpoint, whether it answers a page or a plain list."""
        got = self.call("GET", path)
        return got["items"] if isinstance(got, dict) else got


class Rehearsal:
    def __init__(self, args: argparse.Namespace, work: Path) -> None:
        self.args, self.work = args, work
        self.out = Path(args.out).resolve()
        self.out.mkdir(parents=True, exist_ok=True)
        self.book = Book(self.out)
        self.plant = P.PlantSim()
        self.stack: Any = None
        self.firewall: Optional[Firewall] = None
        self.pc: Optional[CollectorPC] = None
        self.api: Optional[Api] = None
        self.plant_id = self.line_id = ""
        self.machine_ids: dict[str, str] = {}
        self.connections: dict[str, str] = {}
        self.hour_off: Any = None

    # ---- the company, when no browser makes it ------------------------------------------------------
    def make_machines(self) -> None:
        """The plant, the line and its 14 machines, whatever is still missing."""
        api = self.api
        assert api is not None
        if not self.line_id:
            self.plant_id = api.call("POST", "/plants", json={"name": "Sample Bottling plant"})["id"]
            self.line_id = api.call("POST", f"/plants/{self.plant_id}/lines", json={"name": "Sample Line 1"})["id"]
        have = self.machines_on_the_line()
        for m in P.MACHINES:
            if m.name not in have:
                api.call("POST", f"/lines/{self.line_id}/machines", json={"name": m.name})
        have = self.machines_on_the_line()
        self.machine_ids = {m.key: have[m.name] for m in P.MACHINES}

    def machines_on_the_line(self) -> dict[str, str]:
        return {m["name"]: m["id"] for m in self.api.items(f"/lines/{self.line_id}/machines")}  # type: ignore[union-attr]

    # ---- the plant PC and the connections -----------------------------------------------------------
    def install_collector(self) -> None:
        api = self.api
        assert api is not None and self.firewall is not None
        made = api.call("POST", "/api-keys",
                        json={"name": "rehearsal plant PC", "scopes": ["ingest:write", "jobs:read"],
                              "line_ids": [self.line_id]})
        key, self.key_id = made["key"], made["record"]["id"]
        self.pc = CollectorPC(self.work, self.firewall, key)
        code, said = self.pc.command("doctor")
        (self.out / "collector-doctor.txt").write_text(said, encoding="utf-8")
        self.pc.start()
        assert code == 0, f"collector doctor exited {code}: {said[-800:]}"

    def create_connections_by_api(self) -> None:
        for conn, (kind, label) in P.CONNECTIONS.items():
            if conn not in self.connections:
                self.connections[conn] = self.api.call("POST", "/connections", json={  # type: ignore[union-attr]
                    "line_id": self.line_id, "kind": kind, "endpoint_label": label})["id"]

    def type_the_addresses(self) -> None:
        assert self.pc is not None
        for conn, cid in self.connections.items():
            args = [a for s in self.plant.settings(conn) for a in ("--set", s)]
            code, said = self.pc.command("connection", "set", cid, *args)
            assert code == 0, f"collector connection set ({conn}): {said[-800:]}"

    def map_items(self, conn: str) -> list[dict[str, Any]]:
        items = []
        for m in (m for m in P.MACHINES if m.conn == conn):
            for role, tag in ROLE_TAGS:
                params: dict[str, Any] = {}
                if role == "run_state":
                    params = RUN_PARAMS
                elif role == "good_count":
                    params = {"ideal_cycle_seconds": m.ideal_cycle_s}
                elif role == "fault_code":
                    params = {"reasons": P.REASONS}
                items.append({"address": self.plant.address(m, tag), "machine_id": self.machine_ids[m.key],
                              "role": role, "params": params})
        return items

    def wait_waiting(self) -> None:
        """The node announced itself before the collector connected: the connect page is told it is waiting."""
        cid = self.connections["B"]
        if self.api.call("GET", f"/connections/{cid}/browse")["items"]:  # type: ignore[union-attr]
            return                                            # it has announced itself again since: nothing to wait for

        def told() -> bool:
            self.plant.nudge()
            return bool(self.api.call("GET", f"/connections/{cid}")["health"].get("waiting_nodes"))  # type: ignore[union-attr]

        until(told, 150, "nothing says the node is waited for", every=5)

    def wait_browsed(self) -> None:
        self.wait_waiting()

        def seen() -> bool:
            got = self.api.call("GET", f"/connections/{self.connections['B']}/browse")  # type: ignore[union-attr]
            if len(got["items"]) < len(self.map_items("B")):
                self.plant.rebirth()
                return False
            return all(len(self.api.call("GET", f"/connections/{cid}/browse")["items"])  # type: ignore[union-attr]
                       >= len(self.map_items(c)) for c, cid in self.connections.items())

        try:
            until(seen, 180, "the collector did not report what each source holds", every=5)
        except AssertionError as e:
            counts = {c: (len(self.api.call("GET", f"/connections/{cid}/browse")["items"]),  # type: ignore[union-attr]
                          len(self.map_items(c))) for c, cid in self.connections.items()}
            raise AssertionError(f"{e}; listed/needed per source: {counts}") from None

    def map_and_turn_on_by_api(self) -> None:
        for conn, cid in self.connections.items():
            self.api.call("PUT", f"/connections/{cid}/map", json={"items": self.map_items(conn)})  # type: ignore[union-attr]
            self.api.call("POST", f"/connections/{cid}/status", json={"on": True})  # type: ignore[union-attr]

    def wait_for_values(self) -> None:
        def all_there() -> bool:
            self.plant.rebirth()
            return reconcile.caught_up(self.args.database_url, self.plant, self.connections)

        until(all_there, 120, "the first values did not arrive", every=10)

    # ---- the run ------------------------------------------------------------------------------------
    def start(self) -> None:
        import stack

        import people

        if not any(n.key == "technician" for n in stack.NEWCOMERS):     # one more person to invite, and to leave
            # Before the seed: it gives every newcomer the sign-in row that joining a company points at.
            stack.NEWCOMERS = people.NEWCOMERS = (*people.NEWCOMERS, people.Newcomer("technician", "Sample Technician"))
        stack.migrate(self.args.database_url)
        stack.seed(self.args.database_url)
        self.stack = stack.Stack(self.args)
        self.info = self.stack.start()
        self.firewall = Firewall(self.work, self.args.api_port)
        self.plant.start()

    def begin_shift(self) -> None:
        """The shift starts, and with it the source whose clock is an hour off (brief 366)."""
        self.plant.begin()
        self.hour_off = clocks.HourOff(self)
        self.hour_off.start()

    def after_shift(self) -> None:
        self.plant.wait_for(P.SHIFT_S + 2)
        assert self.plant.error is None, f"the simulated plant failed: {self.plant.error!r}"
        try:
            until(lambda: reconcile.caught_up(self.args.database_url, self.plant, self.connections), 240,
                  "the collector did not catch up", every=5)
        except AssertionError as e:
            print(f"  {e} (the comparison will name what is missing)")
        time.sleep(20)                                    # gaps and the last rebuild

    def numbers(self) -> dict[str, Any]:
        got = reconcile.check(self.args.database_url, self.api, self.line_id, self.plant, self.connections,
                              self.machine_ids)
        got["checks"] += clocks.checks(self.api, self.line_id, self.connections, self.hour_off)
        return got

    def run_without_web(self) -> dict[str, Any]:
        self.api = Api(self.stack, self.info["user_id"], self.info["tenant_id"], self.info["email"])
        b = self.book
        b.step("admin", "Plant, line and machines", self.make_machines)
        b.step("IT", "Install and start the collector", self.install_collector)
        b.step("controls", "Make the connections and type their addresses",
               lambda: (self.create_connections_by_api(), self.type_the_addresses(), self.wait_browsed()))
        b.step("controls", "Approve the maps and turn on",
               lambda: (self.map_and_turn_on_by_api(), self.wait_for_values()))
        self.begin_shift()
        b.step("plant", "A shift with scripted stops and three dropped links", self.after_shift)
        return self.numbers()

    def close(self) -> None:
        if self.pc is not None:
            (self.out / "collector.log").write_text(self.pc.tail(200_000), encoding="utf-8")
            self.pc.stop()
        for closing in (self.hour_off.stop if self.hour_off else None, self.plant.stop, self.firewall.close if self.firewall else None,
                        self.stack.stop if self.stack else None):
            if closing is not None:
                try:
                    closing()
                except Exception as e:                    # noqa: BLE001 - the report is already written
                    print(f"  while closing: {e}")


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="The pilot rehearsal (SIMULATED plant).")
    ap.add_argument("--database-url", required=True, help="an EMPTY throwaway Postgres database")
    ap.add_argument("--out", default="rehearsal-out")
    ap.add_argument("--no-web", action="store_true", help="numbers only, through the API, no browser")
    ap.add_argument("--skip-build", action="store_true")
    ap.add_argument("--web-port", type=int, default=3166)
    ap.add_argument("--api-port", type=int, default=8166)
    ap.add_argument("--auth-port", type=int, default=9166)
    args = ap.parse_args(argv)
    work = Path(tempfile.mkdtemp(prefix="racklore-rehearsal-"))
    run = Rehearsal(args, work)
    numbers: dict[str, Any] = {}
    failures = 1
    try:
        run.start()
        if args.no_web:
            numbers = run.run_without_web()
        else:
            import journey

            numbers = journey.run(run)
    finally:
        path, failures = report(run.out, run.book, numbers, run.plant.events, {"mode": "api" if args.no_web else "web"})
        run.close()
        shutil.rmtree(work, ignore_errors=True)
    print(path.read_text(encoding="utf-8"))
    if not numbers:
        return 1
    return 1 if failures else 0


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
