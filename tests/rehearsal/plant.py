"""The rehearsal's plant (brief 345): 14 machines over OPC UA and MQTT, scripted stops, a link that drops three ways,
one PLC that goes away and one whose clock is 7 minutes behind. SIMULATED; everything on 127.0.0.1; nothing is writable.

The schedule is data. What the plant did is its publish log (``PlantSim.log``): every value, with the time the plant
stamped on it. Nothing else is the truth."""
from __future__ import annotations

import asyncio
import multiprocessing
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from truth import FAULTED, IDLE, RUNNING, STOPPED, Reading

UTC = timezone.utc

# ---- the schedule -------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Machine:
    key: str
    name: str                      # as the asset register spells it (the names the product keeps)
    misspelt: str                  # as other files spell it
    conn: str
    ideal_cycle_s: float = 0.5
    per_s: int = 1                 # parts a second while running (one every ideal cycle would be 2)

    @property
    def tag(self) -> str:
        """What the controls engineer called it in the PLC: the other spelling."""
        return self.misspelt.replace(" ", "_")


@dataclass(frozen=True)
class Stop:
    machine: str
    at: float                      # seconds after the shift starts
    seconds: float
    state: int
    code: str = ""


MACHINES: tuple[Machine, ...] = (
    Machine("M01", "Depalletizer", "Depalletiser", "A"),
    Machine("M02", "Bottle rinser", "Rinser 1", "A"),
    Machine("M03", "Filler", "Filer", "A"),
    Machine("M04", "Capper", "Caper", "A"),
    Machine("M05", "Labeler", "Labeller", "A"),
    Machine("M06", "Date coder", "Datecoder", "A"),
    Machine("M07", "Fill level inspector", "Fill level inspecter", "B"),
    Machine("M08", "Shrink wrapper", "Shrinkwrapper", "B"),
    Machine("M09", "Case packer", "Case-packer", "B"),
    Machine("M10", "Case sealer", "Case sealor", "B"),
    Machine("M11", "Checkweigher", "Check weigher", "B"),
    Machine("M12", "Case coder", "Casecoder", "B"),
    Machine("M13", "Palletizer", "Palletiser", "C"),
    Machine("M14", "Stretch wrapper", "Stretchwrapper", "D"),
)

CONNECTIONS = {"A": ("opcua", "Packaging PLC"), "B": ("mqtt", "Utility broker"),
               "C": ("opcua", "Old palletizer PLC"), "D": ("opcua", "Wrapper PLC")}

REASONS = {"F12": "Jam at infeed", "F07": "Low air pressure", "F21": "Motor overload", "S01": "Operator break"}

STOPS: tuple[Stop, ...] = (
    Stop("M03", 60, 200, FAULTED, "F12"),        # the long one: the operator takes it from the map
    Stop("M05", 90, 40, IDLE),
    Stop("M08", 120, 60, FAULTED, "F07"),
    Stop("M01", 150, 30, STOPPED, "S01"),
    Stop("M14", 170, 60, FAULTED, "F21"),
    Stop("M10", 300, 45, IDLE),
    Stop("M02", 322, 40, FAULTED, "F07"),        # starts inside the short drop
    Stop("M06", 400, 80, STOPPED, "S01"),        # running into the long drop
    Stop("M04", 440, 30, FAULTED, "F12"),        # wholly inside the long drop
    Stop("M09", 640, 50, FAULTED, "F21"),        # MQTT, while the other link is in trouble
    Stop("M03", 750, 60, FAULTED, "F12"),        # the same fault again: "what fixed it last time"
)

#: the machine that holds the line back at the end: every other one waits for product once, late in the shift (the
#: palletizer before its PLC goes away), which starts its active period again
CONSTRAINT = "M08"
STOPS += tuple(Stop(k, at, 12, IDLE) for k, at in (
    ("M13", 465), ("M01", 780), ("M02", 784), ("M04", 788), ("M05", 792), ("M06", 796), ("M07", 800),
    ("M09", 804), ("M10", 808), ("M11", 812), ("M12", 816), ("M14", 820), ("M03", 830)))

#: seconds after the start, and how long the collector's link to PLC A is cut
CUTS: dict[str, tuple[tuple[float, float], ...]] = {
    "short": ((320, 15),),                        # inside the server's queue: nothing may be lost
    "long": ((420, 90),),                         # longer than the queue: a gap
    "again": ((600, 30), (631.5, 60)),            # lost again before the collector has caught up, under full load
}
LOAD = (595.0, 105.0)                             # every core of the collector's PC busy
GONE = ("C", 500.0)                               # this PLC goes away and does not come back
BEHIND = ("D", timedelta(minutes=7))              # this PLC's clock
SHIFT_S = 900.0
QUEUE_CAP = 40                                    # values the PLC's server keeps per tag while a link is down (1 a second)


def ideal(key: str) -> float:
    return next(m for m in MACHINES if m.key == key).ideal_cycle_s


def scheduled(key: str, elapsed: float) -> tuple[int, str]:
    """(state, fault code) the machine is in this many seconds into the shift."""
    for s in STOPS:
        if s.machine == key and s.at <= elapsed < s.at + s.seconds:
            return s.state, s.code
    return RUNNING, ""


# ---- the servers ----------------------------------------------------------------------------------------------------

def now_ms() -> datetime:
    t = datetime.now(UTC)
    return t.replace(microsecond=t.microsecond // 1000 * 1000)


def _opcua_server(machines: list[Machine], behind: timedelta):
    from asyncua import ua

    from plantsim.servers.opcua import OpcuaPlc

    class LinePlc(OpcuaPlc):
        """plantsim's PLC with one node set per machine, and a real server's cap on its queues."""

        def __init__(self) -> None:
            super().__init__(clock=lambda: now_ms() - behind)
            self.types = {f"{m.tag}.{t}": vt for m in machines for t, vt in (
                ("State", ua.VariantType.Int32), ("FaultCode", ua.VariantType.String),
                ("GoodCount", ua.VariantType.Int32), ("RejectCount", ua.VariantType.Int32))}

        def node_id(self, name: str) -> str:
            return f"ns={self._ns};s=Line.{name}"

        async def start(self) -> None:
            from asyncua import Server

            srv = Server()
            await srv.init()
            srv.iserver.max_monitored_item_queue_size = QUEUE_CAP
            srv.set_endpoint(self.endpoint)
            srv.set_security_policy([ua.SecurityPolicyType.NoSecurity])
            self._ns = await srv.register_namespace("urn:rehearsal:line")
            obj = await srv.nodes.objects.add_object(self._ns, "Line")
            for name, vt in self.types.items():
                value = self.values.get(name, ("" if vt == ua.VariantType.String else 0, None, True))[0]
                self._nodes[name] = await obj.add_variable(ua.NodeId(f"Line.{name}", self._ns), name, value, vt)
            self._watch_writes(srv)
            await srv.start()
            self._move_publishing_on_transfer(srv)
            self._serve_clock(srv, self.clock)
            self._server, self.up = srv, True
            for name, (value, ts, good) in list(self.values.items()):
                await self._write(name, value, ts, good)

    return LinePlc()


def _edge(machines: list[Machine]):
    from plantsim.servers import mqtt as M

    F = M.F
    TYPES = {"State": F.INT32, "FaultCode": F.STRING, "GoodCount": F.INT32, "RejectCount": F.INT32}

    class LineEdge(M.SparkplugEdge):
        """plantsim's Sparkplug node with one metric set per machine."""

        def __init__(self) -> None:
            super().__init__()
            names = [f"{m.tag}/{t}" for m in machines for t in TYPES]
            self.names = {n: n for n in names}
            self.aliases = {n: M.FIRST_ALIAS + i for i, n in enumerate(names)}

        def _metric(self, n: str, name: Optional[str], ts: datetime):
            value, vts, _good = self.values[n]
            return F.metric(name, value, TYPES[n.split("/")[1]], alias=self.aliases[n], ts_ms=M.ms(vts or ts))

        def birth(self, ts: datetime, **_kw: Any) -> None:
            with self._lock:
                self.bdseq += 1
                self.seq = 0
                self._publish(F.topic("NBIRTH"), F.nbirth(seq=self._next_seq(), bdseq=self.bdseq))
                metrics = [self._metric(n, self.names[n], ts) for n in self.values]
                self._publish(F.topic("DBIRTH", M.DEVICE), F.payload(metrics, seq=self._next_seq(), ts_ms=M.ms(ts)))

        def data(self, names: list[str], ts: Optional[datetime] = None) -> None:
            with self._lock:
                metrics = [self._metric(n, None, ts or now_ms()) for n in names]
                self._publish(F.topic("DDATA", M.DEVICE),
                              F.payload(metrics, seq=self._next_seq(), ts_ms=M.ms(ts or now_ms())))

    return LineEdge()


class Relay:
    """The network between the collector and one PLC: a plain TCP relay that can be cut and restored."""

    def __init__(self, to_port: int) -> None:
        import net

        self.cloud = net.Cloud()

        async def relay(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            up_reader, up_writer = await asyncio.open_connection("127.0.0.1", to_port)
            self.cloud._writers.add(up_writer)
            try:
                await asyncio.gather(net._pipe(reader, up_writer), net._pipe(up_reader, writer))
            finally:
                self.cloud._writers.discard(up_writer)

        self.port = self.cloud._open(relay)


class PlantSim:
    """The running plant. ``start`` serves the initial values, ``begin`` runs the shift by the clock."""

    def __init__(self, say: Callable[[str], None] = print) -> None:
        self.say = say
        self.log: list[Reading] = []
        self._lock = threading.Lock()
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, name="rehearsal-plant", daemon=True).start()
        self.by_conn = {c: [m for m in MACHINES if m.conn == c] for c in CONNECTIONS}
        self.plcs: dict[str, Any] = {}
        self.relays: dict[str, Relay] = {}
        self.edge: Any = None
        self.state: dict[str, tuple[int, str]] = {}
        self.counts = {m.key: [0, 0] for m in MACHINES}
        self.gone: set[str] = set()
        self.t0: Optional[datetime] = None
        self.done = threading.Event()
        self.events: list[dict[str, Any]] = []           # what was done to the plant and when, for the report
        self.error: Optional[BaseException] = None
        self._task: Any = None

    def _do(self, coro: Any, timeout: float = 60.0) -> Any:
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)

    # ---- addresses --------------------------------------------------------------------------------------------------
    def behind(self, conn: str) -> timedelta:
        return BEHIND[1] if conn == BEHIND[0] else timedelta(0)

    def address(self, m: Machine, tag: str) -> str:
        if CONNECTIONS[m.conn][0] == "mqtt":
            return self.edge.address(f"{m.tag}/{tag}")
        return self.plcs[m.conn].node_id(f"{m.tag}.{tag}")

    def settings(self, conn: str) -> list[str]:
        """What a person types on the collector's PC for this source."""
        if CONNECTIONS[conn][0] == "mqtt":
            return ["host=127.0.0.1", f"port={self.edge.port}", "tls=false"]
        return [f"endpoint=opc.tcp://127.0.0.1:{self.relays[conn].port}/plantsim/"]

    # ---- life -------------------------------------------------------------------------------------------------------
    def start(self) -> "PlantSim":
        async def go() -> None:
            for conn, (kind, _label) in CONNECTIONS.items():
                if kind == "opcua":
                    plc = _opcua_server(self.by_conn[conn], self.behind(conn))
                    await plc.start()
                    self.plcs[conn] = plc
            self.edge = _edge(self.by_conn["B"])
            self.edge.connect()
            for m in MACHINES:
                # Before the shift nothing runs: a machine that says running while its counter stands still is one
                # the product will not let a person approve in a group (brief 365).
                await self._publish(m, {"State": IDLE, "FaultCode": "", "GoodCount": 0, "RejectCount": 0})
                self.state[m.key] = (IDLE, "")
            self.edge.birth(now_ms())

        self._do(go())
        self.relays = {c: Relay(p.port) for c, p in self.plcs.items()}
        return self

    async def _publish(self, m: Machine, values: dict[str, Any]) -> None:
        ts = now_ms() - self.behind(m.conn)
        roles = {"State": "run_state", "FaultCode": "fault_code", "GoodCount": "good_count",
                 "RejectCount": "reject_count"}
        for tag, value in values.items():
            with self._lock:
                self.log.append(Reading(m.conn, m.key, roles[tag], self.address(m, tag), ts, value))
            if CONNECTIONS[m.conn][0] == "mqtt":
                self.edge.put(f"{m.tag}/{tag}", value, ts, send=f"{m.tag}/{tag}" in self.edge.values)
            else:
                await self.plcs[m.conn].put(f"{m.tag}.{tag}", value, ts)

    def rebirth(self) -> None:
        """The edge node announces itself again (what an operator does on the node while commissioning a new host)."""
        self.loop.call_soon_threadsafe(lambda: self.edge.birth(now_ms()))

    def nudge(self) -> None:
        """One value by its number only, as a node sends after announcing itself before anyone listened (brief 358)."""
        self.loop.call_soon_threadsafe(lambda: self.edge.data(list(self.edge.values)[:1]))

    def readings(self) -> list[Reading]:
        with self._lock:
            return list(self.log)

    def _note(self, what: str) -> None:
        elapsed = (datetime.now(UTC) - self.t0).total_seconds() if self.t0 else 0.0
        self.events.append({"at_s": round(elapsed, 1), "what": what})
        self.say(f"  plant  {elapsed:6.1f} s  {what}")

    def elapsed(self) -> float:
        return (datetime.now(UTC) - self.t0).total_seconds() if self.t0 else 0.0

    def wait_for(self, seconds: float) -> None:
        while self.elapsed() < seconds and self.error is None:
            time.sleep(0.5)

    def begin(self) -> None:
        self.t0 = now_ms()
        self._note("the shift starts")
        self._task = asyncio.run_coroutine_threadsafe(self._shift(), self.loop)
        for name, cuts in CUTS.items():
            for at, seconds in cuts:
                self._at(at, lambda n=name, s=seconds: self._cut("A", n, s))
                self._at(at + seconds, lambda n=name: self._restore("A", n))
        self._at(LOAD[0], self._load)
        self._at(GONE[1], self._go_away)

    def _at(self, seconds: float, what: Callable[[], None]) -> None:
        def run() -> None:
            try:
                what()
            except BaseException as e:                              # noqa: BLE001 - reported, never swallowed
                self.error = e

        threading.Timer(max(0.0, seconds - self.elapsed()), run).start()

    def _cut(self, conn: str, name: str, seconds: float) -> None:
        self._note(f"link to PLC {conn} cut ({name}, {seconds:.0f} s)")
        self.relays[conn].cloud.cut()

    def _restore(self, conn: str, name: str) -> None:
        self.relays[conn].cloud.restore()
        self._note(f"link to PLC {conn} back ({name})")

    def _load(self) -> None:
        cores = multiprocessing.cpu_count()
        self._note(f"every core busy for {LOAD[1]:.0f} s ({cores} cores)")
        busy = f"import time\nend = time.time() + {LOAD[1]}\nwhile time.time() < end: pass"
        for _ in range(cores):
            # A new program, not a fork: a forked child keeps the relay's listening socket, so a link cut later
            # could not be brought back.
            subprocess.Popen([sys.executable, "-c", busy])

    def _go_away(self) -> None:
        conn = GONE[0]
        self.gone.add(conn)
        self.relays[conn].cloud.cut()
        self._do(self.plcs[conn].stop())
        self._note(f"PLC {conn} goes away and stays away")

    async def _shift(self) -> None:
        try:
            tick = 0
            while self.elapsed() < SHIFT_S:
                tick += 1
                for m in MACHINES:
                    if m.conn in self.gone:
                        continue
                    want = scheduled(m.key, self.elapsed())
                    values: dict[str, Any] = {}
                    if want != self.state[m.key]:
                        was, self.state[m.key] = self.state[m.key], want
                        if want[1] != was[1]:
                            values["FaultCode"] = want[1]       # the reason is there when the state says it stopped
                        if want[0] != was[0]:
                            values["State"] = want[0]
                    if want[0] == RUNNING:
                        good, reject = self.counts[m.key]
                        good += m.per_s
                        values["GoodCount"] = good
                        if tick % 10 == 0:
                            reject += 1
                            values["RejectCount"] = reject
                        self.counts[m.key] = [good, reject]
                    if values:
                        await self._publish(m, values)
                await asyncio.sleep(max(0.0, self.t0.timestamp() + tick - time.time()))
            self._note("the line stops being driven: the last values stand")
        except BaseException as e:                              # noqa: BLE001
            self.error = e
            raise
        finally:
            self.done.set()

    def stop(self) -> None:
        async def go() -> None:
            for c, plc in self.plcs.items():
                if c not in self.gone:
                    await plc.stop()
            self.edge.stop()

        try:
            self._do(go())
            for r in self.relays.values():
                r.cloud.close()
        finally:
            self.loop.call_soon_threadsafe(self.loop.stop)


__all__ = ["BEHIND", "CONNECTIONS", "CUTS", "FAULTED", "GONE", "IDLE", "LOAD", "MACHINES", "Machine", "PlantSim",
           "QUEUE_CAP", "REASONS", "RUNNING", "SHIFT_S", "STOPPED", "STOPS", "Stop", "ideal", "scheduled"]
