"""Pilot dress rehearsal (brief 139): one synthetic plant through all 30 days, through the public API only.

    python scripts/rehearse_pilot.py --api http://localhost:8000          # local stack (infra/docker-compose.yml)
    python scripts/rehearse_pilot.py --api https://staging.example.test  # staging

Credentials come from the environment and are never printed: ``RACKLORE_API_TOKEN`` (a Supabase user JWT, sent as
``Authorization: Bearer``) or ``RACKLORE_API_KEY`` (sent as ``X-API-Key``). A dev stack (APP_ENV=dev) needs neither.

The plant is "Lakeside Bottling, Line 2" from ``data/rehearsal`` (invented; see ``stops.json`` for the ground truth).
The walk, as a plant would do it:

  IT review signed off -> day 1 import, files as exported (no cleanup) -> day-one report -> 30 days of stops
  replayed: a tech opens troubleshoot on each, confirms or rejects the answer, logs the fix -> day-25 results
  report (MTTR and repeat stops checked against the hand calculation in docs/runbooks/pilot-rehearsal.md) ->
  case study draft (brief 136) -> approval link.

Every step prints pass / fail; the run writes ``rehearsal-report.md``. Exit code 0 only when every step passed.

The clock. Against a server the clock cannot be moved, so the data is shifted so that the 30 pilot days are over
and today is day 31 (the CMMS exports and the stop log are rewritten with the shift; nothing in ``data/rehearsal``
changes). The tracker's window then ends today, but the CMMS exports imported by then end on day 25, so the day-25
numbers are checked against the same hand calculation. The pilot plan's clock starts when IT signs off (today), so
checks that need a moved clock (the day-25 "results" stage, case-study windows with data) are reported as ``skip`` or
relaxed. The e2e test (tests/e2e/test_pilot_rehearsal.py) runs the same walk in-process against Postgres with a
simulated clock and checks everything.

Read-only toward plant systems: this script only calls the Racklore API. It never writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "rehearsal"
REPORT = "rehearsal-report.md"
CRITERIA = [{"key": "mttr_repeat_faults", "target": 20}, {"key": "cited_answers_verified", "target": 90}]


# ---- the plant ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Stop:
    wo: str
    machine: str
    code: str
    start: datetime
    minutes: int
    note: str

    @property
    def end(self) -> datetime:
        return self.start + timedelta(minutes=self.minutes)


@dataclass(frozen=True)
class Plant:
    spec: dict[str, Any]
    stops: tuple[Stop, ...]
    day1: date

    def day(self, n: int) -> date:
        return self.day1 + timedelta(days=n - 1)

    def day_of(self, t: datetime) -> int:
        return (t.date() - self.day1).days + 1


def load_plant(data: Path = DATA, shift_days: int = 0) -> Plant:
    spec = json.loads((data / "stops.json").read_text(encoding="utf-8"))
    sh = timedelta(days=shift_days)
    stops = tuple(Stop(s["wo"], s["machine"], s["code"], datetime.fromisoformat(s["start"]).replace(tzinfo=timezone.utc) + sh,
                       int(s["minutes"]), s["note"]) for s in spec["stops"])
    return Plant(spec, stops, date.fromisoformat(spec["day1"]) + sh)


# ---- the hand calculation (docs/runbooks/pilot-rehearsal.md shows it worked out) ----------------------------

def hand_kpis(stops: list[Stop]) -> dict[str, Any]:
    """MTTR (mean of stop -> running again, hours, 2 places, half up) and repeat stops (machine + fault code seen
    2 or more times in the window: the rule ``rules.line_health`` uses today). Plain arithmetic, no product code."""
    from decimal import ROUND_HALF_UP, Decimal

    if not stops:
        return {"stops": 0, "minutes": 0, "mttr_hours": None, "repeat_faults": 0}
    minutes = sum(s.minutes for s in stops)
    mttr = Decimal(minutes) / Decimal(60) / Decimal(len(stops))
    groups: dict[tuple[str, str], int] = {}
    for s in stops:
        groups[(s.machine, s.code)] = groups.get((s.machine, s.code), 0) + 1
    return {"stops": len(stops), "minutes": minutes,
            "mttr_hours": float(mttr.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
            "repeat_faults": sum(1 for n in groups.values() if n >= 2)}


def expected(plant: Plant, through: Optional[date] = None) -> dict[str, dict[str, Any]]:
    """Hand numbers for the 30 days before day 1 and for day 1 up to ``through`` (default: the report day, 25)."""
    start = datetime.combine(plant.day1, datetime.min.time(), tzinfo=timezone.utc)
    through = through or plant.day(plant.spec["report_day"])
    report = datetime.combine(through, datetime.min.time(), tzinfo=timezone.utc) + timedelta(days=1)
    before = [s for s in plant.stops if start - timedelta(days=30) <= s.start < start]
    pilot = [s for s in plant.stops if start <= s.start < report]
    return {"baseline": hand_kpis(before), "pilot": hand_kpis(pilot)}


# ---- files as the plant exports them -------------------------------------------------------------------------

_ISO_D = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_US_D = re.compile(r"\b(\d{2})/(\d{2})/(\d{4})\b")


def shift_text(text: str, days: int) -> str:
    """Move every date in an export by ``days`` (ISO yyyy-mm-dd and US mm/dd/yyyy, the two the exports use)."""
    if not days:
        return text

    def iso(m):
        return (date(int(m[1]), int(m[2]), int(m[3])) + timedelta(days=days)).isoformat()

    def us(m):
        d = date(int(m[3]), int(m[1]), int(m[2])) + timedelta(days=days)
        return f"{d.month:02d}/{d.day:02d}/{d.year}"

    return _US_D.sub(us, _ISO_D.sub(iso, text))


def text_pdf(text: str) -> bytes:
    """A plain PDF from a text manual (pages split on form feed), Courier so the columns stay apart."""
    pages = [p.strip("\n").splitlines() for p in text.split("\f")]
    objs: list[bytes] = []
    kids = []
    font_id = 3 + 2 * len(pages)
    for i, lines in enumerate(pages):
        body = ["BT /F1 7 Tf 9 TL 24 800 Td"]
        for ln in lines:
            esc = ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            body.append(f"({esc}) Tj T*")
        body.append("ET")
        stream = "\n".join(body).encode("latin-1", "replace")
        page_id, content_id = 3 + 2 * i, 4 + 2 * i
        kids.append(f"{page_id} 0 R")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 {font_id} 0 R "
                    f">> >> /Contents {content_id} 0 R >>".encode())
        objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    head = [b"<< /Type /Catalog /Pages 2 0 R >>",
            f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(pages)} >>".encode()]
    allobjs = head + objs + [b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>"]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for n, o in enumerate(allobjs, start=1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(allobjs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(allobjs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


# ---- clocks --------------------------------------------------------------------------------------------------

class RealClock:
    """A live server: the clock does not move. ``simulated`` False makes clock-only checks report skip."""
    simulated = False

    def set(self, when: datetime) -> None:  # noqa: D401 - nothing to move
        return None


# ---- steps ---------------------------------------------------------------------------------------------------

class StepFailed(Exception):
    pass


@dataclass
class Step:
    n: int
    day: str
    name: str
    status: str = "pass"            # pass | fail | skip
    detail: str = ""


@dataclass
class Rehearsal:
    http: Any                                       # httpx.Client (or FastAPI TestClient) with base URL + auth
    clock: Any = field(default_factory=RealClock)   # .set(datetime) and .simulated
    plant: Plant = field(default_factory=load_plant)
    shift_days: int = 0
    tag: str = field(default_factory=lambda: uuid.uuid4().hex[:6])
    report_through: Optional[date] = None           # last pilot day the CMMS exports cover at the report (day 25)
    out: Callable[[str], None] = print
    steps: list[Step] = field(default_factory=list)
    ids: dict[str, Any] = field(default_factory=dict)
    numbers: dict[str, Any] = field(default_factory=dict)

    # -- plumbing --
    def _call(self, method: str, path: str, ok=(200, 201, 202, 204), **kw) -> Any:
        r = self.http.request(method, path, **kw)
        if r.status_code not in ok:
            raise StepFailed(f"{method} {path} -> {r.status_code}: {r.text[:300]}")
        if r.status_code == 204 or not r.content:
            return None
        if "application/json" in r.headers.get("content-type", ""):
            return r.json()
        return r.content

    def get(self, path, **kw):
        return self._call("GET", path, **kw)

    def post(self, path, **kw):
        return self._call("POST", path, **kw)

    def check(self, cond: bool, what: str) -> None:
        if not cond:
            raise StepFailed(what)

    def at(self, n: int, hour: int = 7, minute: int = 0) -> datetime:
        return datetime.combine(self.plant.day(n), datetime.min.time(), tzinfo=timezone.utc).replace(
            hour=hour, minute=minute)

    def run_step(self, day: str, name: str, fn: Callable[[], Optional[str]]) -> bool:
        st = Step(len(self.steps) + 1, day, name)
        self.steps.append(st)
        if any(s.status == "fail" for s in self.steps[:-1]):
            st.status, st.detail = "skip", "an earlier step failed"
        else:
            try:
                st.detail = fn() or ""
            except StepFailed as exc:
                st.status, st.detail = "fail", str(exc)
            except Exception as exc:  # noqa: BLE001 - a rehearsal reports, it does not crash
                st.status, st.detail = "fail", f"{type(exc).__name__}: {exc}"[:400]
        if st.detail.startswith("SKIP:"):
            st.status, st.detail = "skip", st.detail[5:].strip()
        self.out(f"{st.n:>2}  {st.status.upper():<4}  {st.day:<7} {st.name}" + (f"  -- {st.detail}" if st.detail else ""))
        return st.status != "fail"

    def file(self, rel: str) -> bytes:
        raw = (DATA / rel).read_bytes()
        if rel.endswith(".csv") and self.shift_days:
            return shift_text(raw.decode("utf-8"), self.shift_days).encode("utf-8")
        return raw

    def wait_job(self, job_id: str, timeout: float = 60.0) -> dict:
        end = time.monotonic() + timeout
        while True:
            s = self.get(f"/jobs/{job_id}")
            if s["state"] in ("succeeded", "failed"):
                if s["state"] == "failed":
                    raise StepFailed(f"job {job_id} failed: {json.dumps(s.get('error'))[:300]}")
                return s
            if time.monotonic() > end:
                raise StepFailed(f"job {job_id} still {s['state']} after {timeout:.0f}s")
            time.sleep(0.1)

    # -- the walk --
    def run(self) -> bool:
        p = self.plant
        self.out(f"Pilot rehearsal: {p.spec['plant']}, {p.spec['line']} | day 1 = {p.day1} | run {self.tag}")
        self.run_step("setup", "API is up", self.s_health)
        self.run_step("setup", "Plant, line and machines", self.s_setup)
        self.run_step("day -3", "Pilot plan with success criteria; IT review link sent", self.s_plan)
        self.run_step("day -2", "IT reads the pack, asks a question; the admin answers", self.s_it_question)
        self.run_step("day 1", "IT signs off: the 30-day clock starts", self.s_it_approve)
        self.run_step("day 1", "Line pilot started with the plant's cost of downtime", self.s_pilot)
        self.run_step("day 1", "PLC project (L5X) imported", self.s_plc)
        self.run_step("day 1", "Manuals imported; fault codes confirmed by a person", self.s_manuals)
        self.run_step("day 1", "Spare-parts list imported", self.s_spares)
        self.run_step("day 1", "Day-one report from the messy export", self.s_day_one)
        self.run_step("day 1", "A person confirms the CMMS machine names once", self.s_aliases)
        self.run_step("day 1", "CMMS export imported as exported (no cleanup)", self.s_cmms_day1)
        self.run_step("day 1", "Stop log (60 days) imported", self.s_stop_log)
        self.run_step("day 1", "Baseline captured (30 days before the pilot)", self.s_baseline)
        self.run_step("day 1-25", "Stops replayed: troubleshoot, verdict, fix logged", lambda: self.s_replay(1, 25))
        self.run_step("day 25", "CMMS export (last 30 days) imported again", lambda: self.s_cmms("maximo_wo_export_2027-01-28.csv"))
        self.run_step("day 25", "Clock in the results stage", self.s_results_stage)
        self.run_step("day 25", "Results report: MTTR and repeat stops match the hand calculation", self.s_day25)
        self.run_step("day 25", "Pilot report PDF and plan results PDF", self.s_pdfs)
        self.run_step("day 26-30", "Stops replayed to the end of the pilot", lambda: self.s_replay(26, 30))
        self.run_step("day 31", "Final CMMS export imported; pilot ended", self.s_end)
        self.run_step("day 31", "Case study draft from measured results", self.s_case_study)
        self.run_step("day 31", "Sent for approval: the plant's link opens", self.s_approval_link)
        return all(s.status != "fail" for s in self.steps)

    # -- steps --
    def s_health(self):
        self.get("/health")

    def s_setup(self):
        p = self.plant
        self.clock.set(self.at(-3, 9))
        name = p.spec["plant"] if self.clock.simulated else f"{p.spec['plant']} (rehearsal {self.tag})"
        self.ids["plant"] = self.post("/plants", json={"name": name})["id"]
        self.ids["line"] = self.post(f"/plants/{self.ids['plant']}/lines", json={"name": p.spec["line"]})["id"]
        self.ids["machines"] = {
            m["name"]: self.post(f"/lines/{self.ids['line']}/machines", json={"name": m["name"]})["id"]
            for m in p.spec["machines"]}
        return f"{len(self.ids['machines'])} machines"

    def s_plan(self):
        d = self.post(f"/plants/{self.ids['plant']}/pilot", json={"line_id": self.ids["line"], "criteria": CRITERIA})
        self.ids["plan"] = d["plan"]["id"]
        sent = self.post(f"/plans/{self.ids['plan']}/it-review/send",
                         json={"reviewer_name": "Rae Reviewer", "reviewer_email": "it@lakeside.example"})
        self.check(sent["clock"]["stage"] == "it_review", f"clock should hold during IT review: {sent['clock']}")
        self.ids["it_token"] = sent["link"].rsplit("/", 1)[-1]
        return "clock holds in it_review"

    def s_it_question(self):
        self.clock.set(self.at(-2, 10))
        tok = self.ids["it_token"]
        pack = self.get(f"/public/it-review/{tok}")
        self.ids["checklist"] = [i["key"] for i in pack["checklist"]]
        self.check(all(x["we_never"] for x in pack["permissions"]), "every source must say what we never do")
        self.post(f"/public/it-review/{tok}/questions",
                  json={"question": "Does anything write back to the CMMS or the PLC?", "name": "Rae Reviewer"})
        admin = self.get(f"/plans/{self.ids['plan']}/it-review")
        q = admin["questions"][0]["id"]
        self.post(f"/plans/{self.ids['plan']}/it-review/questions/{q}/answer",
                  json={"answer": "No. Files are read-only copies; nothing is written back.", "answered_by": "Pat Admin",
                        "doc_links": ["docs/security/read-only.md"]})

    def s_it_approve(self):
        self.clock.set(self.at(1, 7))
        r = self.post(f"/public/it-review/{self.ids['it_token']}/decision",
                      json={"decision": "approved", "name": "Rae Reviewer", "checklist": self.ids["checklist"]})
        self.check(r["status"] == "approved", f"review not approved: {r['status']}")
        cl = self.get(f"/plans/{self.ids['plan']}/clock")
        self.check(cl["stage"] == "active", f"clock not active after sign-off: {cl}")
        if self.clock.simulated:
            self.check((cl["start"], cl["day"]) == (self.plant.day1.isoformat(), 1), f"clock should start day 1: {cl}")
        return f"start {cl['start']}, day {cl['day']}, results due {cl.get('results_due')}"

    def s_pilot(self):
        s = self.plant.spec
        p = self.post(f"/lines/{self.ids['line']}/pilot", json={
            "start_date": self.plant.day1.isoformat(), "cost_per_hour": s["cost_per_hour"],
            "cost_source": s["cost_source"], "goals": ["Fix stops on Line 2 faster", "Fewer repeat stops"]})
        self.ids["pilot"] = p["id"]

    def s_plc(self):
        mid = self.ids["machines"]["Filler"]
        r = self.post(f"/machines/{mid}/ingest", files={"file": ("L2_Filler.L5X", self.file("plc/L2_Filler.L5X"))})
        self.wait_job(r["job_id"])
        devs = self.get(f"/machines/{mid}/devices")["items"]
        self.check(len(devs) >= 3, f"expected the controller's modules, got {len(devs)}")
        return f"{len(devs)} devices on Filler"

    def s_manuals(self):
        confirmed = 0
        for machine, name in (("Filler", "RF-24_filler_manual"), ("Capper", "CH-12_capper_manual")):
            mid = self.ids["machines"][machine]
            pdf = text_pdf((DATA / "manuals" / f"{name}.txt").read_text(encoding="utf-8"))
            r = self.post(f"/machines/{mid}/fault-codes/manuals", files={"file": (f"{name}.pdf", pdf, "application/pdf")})
            self.wait_job(r["job_id"])
            props = self.get(f"/machines/{mid}/fault-codes/proposals")["items"]
            for pr in props:
                self.post(f"/machines/{mid}/fault-codes/proposals/{pr['id']}/confirm", json={})
                confirmed += 1
        lib = self.get(f"/machines/{self.ids['machines']['Filler']}/fault-codes")
        codes = {c["code"] for c in lib["items"]}
        self.check({"F201", "F310"} <= codes, f"filler fault table not read from the manual: {sorted(codes)}")
        return f"{confirmed} fault codes confirmed"

    def s_spares(self):
        room = self.post(f"/plants/{self.ids['plant']}/storerooms", json={"name": "Line 2 maintenance crib"})
        r = self._call("PUT", f"/storerooms/{room['id']}/items",
                       files={"file": ("lakeside_storeroom_2027-01-04.csv", self.file("spares/lakeside_storeroom_2027-01-04.csv"))})
        self.check(r["items_written"] == 8 and not r["rejected"], f"storeroom import: {r}")
        return "8 items"

    def s_cmms(self, name: str) -> str:
        r = self.post("/work-orders/import", files={"file": (name, self.file(f"cmms/{name}"), "text/csv")})
        if "job_id" in r:
            r = self.wait_job(r["job_id"])["result"]
        self.numbers.setdefault("imports", []).append(r)
        self.check(r["unmatched_rows"] == 0, f"{r['unmatched_rows']} work orders matched no machine (a tenant that "
                   f"already ran a rehearsal has these machine names twice: use a fresh tenant): {r}")
        why = sorted({x["reason"].split(" (")[0] for x in r["rejected"]})
        return (f"{r['total_rows']} rows, {r['imported_rows']} saved, {r['matched_rows']} matched, "
                f"{r['rejected_rows']} rejected" + (f" ({'; '.join(why)})" if why else ""))

    def s_cmms_day1(self):
        return self.s_cmms("maximo_wo_export_2027-01-04.csv")

    def s_stop_log(self):
        name = "line2_stops_2026-12-05_to_2027-02-02.csv"
        r = self.post("/kpis/import", files={"file": (name, self.file(f"stop_log/{name}"), "text/csv")})
        self.check(r["imported_rows"] > 0 and r["unmatched_rows"] == 0 and not r["rejected"], f"stop log: {r}")
        return f"{r['imported_rows']} stops and planned downtime, {r['matched_rows']} matched to machines"

    def s_aliases(self):
        """The day-one report lists CMMS names it could not place; the planner picks the machine for each, once."""
        asset = {m["asset"]: m["name"] for m in self.plant.spec["machines"]}
        done = []
        for m in self.ids["review"]:
            name = asset.get(m["raw"])
            self.check(name is not None, f"day-one asks about an unknown CMMS name {m['raw']!r}")
            top = m["candidates"][0]["machine"] if m["candidates"] else None
            self.post(f"/lines/{self.ids['line']}/machine-aliases",
                      json={"raw_name": m["raw"], "machine_id": self.ids["machines"][name]})
            done.append(f"{m['raw']}={name}" + ("" if top == name else " (picked by hand)"))
        return ", ".join(done) or "nothing to review"

    def s_baseline(self):
        p = self.post(f"/pilots/{self.ids['pilot']}/baseline")
        b = p["baseline"]
        self.numbers["baseline"] = b
        want = expected(self.plant)["baseline"]
        self.check(b.get("failures") == want["stops"], f"baseline failures {b.get('failures')} != {want['stops']} by hand")
        self.check(b.get("mttr_hours") == want["mttr_hours"], f"baseline MTTR {b.get('mttr_hours')} h != {want['mttr_hours']} h by hand")
        self.check(b.get("repeat_faults") == want["repeat_faults"],
                   f"baseline repeat stops {b.get('repeat_faults')} != {want['repeat_faults']} by hand")
        return f"{b['failures']} stops, MTTR {b['mttr_hours']} h, {b['repeat_faults']} repeat"

    def s_day_one(self):
        files = {"work_orders": ("maximo_wo_export_2027-01-04.csv", self.file("cmms/maximo_wo_export_2027-01-04.csv"), "text/csv"),
                 "spares": ("lakeside_storeroom_2027-01-04.csv", self.file("spares/lakeside_storeroom_2027-01-04.csv"), "text/csv")}
        d = self.post(f"/lines/{self.ids['line']}/day-one", files=files)
        self.ids["review"] = d["machines_review"]
        rows = {f["label"]: f["occurrences"] for f in d["faults"]["rows"]}
        self.numbers["day_one"] = rows
        want = {"F201": 4, "C22": 3, "L05": 2, "CP31": 2}           # stops.json, 30 days before day 1
        self.check(rows == want, f"day-one repeat faults {rows} != {want} from the stop list")
        self.check(d["files"]["work_orders"].get("duplicate_rows") == 2, f"2 duplicate rows: {d['files']['work_orders']}")
        return f"top repeat: {d['faults']['rows'][0]['machine']} {d['faults']['rows'][0]['label']}; {d['headline']['text'][:80]}"

    def s_replay(self, first: int, last: int):
        n = right = wrong = 0
        for st in self.plant.stops:
            day = self.plant.day_of(st.start)
            if not first <= day <= last:
                continue
            self.clock.set(st.start + timedelta(minutes=3))
            mid = self.ids["machines"][st.machine]
            # opened by the tech at the stop (server time: the incident log is the tech's, the numbers are the CMMS's)
            inc = self.post("/incidents", json={"title": f"{st.machine} stopped: {st.code}", "machine_id": mid,
                                                "fault_code": st.code})
            a = self.post(f"/machines/{mid}/troubleshoot", json={"fault_code": st.code})
            self.check(not a["refused"], f"troubleshoot refused {st.code}: {a.get('refusal')}")
            text = "; ".join(x["text"] for x in a["causes"] + a["checks"] + a["fix_steps"]) or (a.get("not_covered") or "no answer")
            cites = [{k: v for k, v in c.items() if v is not None} for c in a["citations"]]
            chk = self.post("/answers/check", json={"feature": "troubleshoot", "machine_id": mid,
                                                    "question": f"Fault {st.code}", "answer_text": text, "citations": cites})
            bad = self.plant.spec.get("answers_wrong", {}).get(st.code)
            verdict = "wrong" if bad else "right"
            self.post(f"/answers/{chk['id']}/feedback", json={"verdict": verdict, "what_wrong": bad})
            right += verdict == "right"
            wrong += verdict == "wrong"
            self.clock.set(st.end)
            self.post(f"/incidents/{inc['id']}/status", json={"status": "resolved", "fix_text": st.note})
            n += 1
        self.clock.set(self.at(last, 18))
        return f"{n} stops: {right} answers confirmed right, {wrong} rejected"

    def s_results_stage(self):
        if not self.clock.simulated:
            return "SKIP: live server clock (the pilot clock started at sign-off today)"
        cl = self.get(f"/plans/{self.ids['plan']}/clock")
        self.check((cl["stage"], cl["day"]) == ("results", 25), f"expected results stage on day 25: {cl}")

    def s_day25(self):
        t = self.get(f"/pilots/{self.ids['pilot']}/tracker")
        want = expected(self.plant, self.report_through)
        now = t["now"]
        cmp_ = {c["key"]: c for c in t["compare"]}
        self.numbers["tracker"] = {"now": now, "compare": cmp_}
        got = {"stops": now["failures"], "mttr_hours": now["mttr_hours"], "repeat_faults": now["repeat_faults"]}
        exp = {k: want["pilot"][k] for k in got}
        self.check(got == exp, f"day-25 pilot numbers {got} != hand calculation {exp}")
        b = t["pilot"]["baseline"]
        self.check((b["mttr_hours"], b["repeat_faults"]) == (want["baseline"]["mttr_hours"], want["baseline"]["repeat_faults"]),
                   f"baseline in the report {b} != hand calculation {want['baseline']}")
        drop = round((1 - want["pilot"]["mttr_hours"] / want["baseline"]["mttr_hours"]) * 100)
        self.numbers["mttr_drop_pct"] = drop
        self.post(f"/plans/{self.ids['plan']}/criteria/mttr_repeat_faults/evidence",
                  json={"text": f"Pilot tracker day 25: MTTR {want['baseline']['mttr_hours']} h -> {now['mttr_hours']} h",
                        "value": drop, "ref": f"pilot:{self.ids['pilot']}"})
        self.post(f"/plans/{self.ids['plan']}/criteria/mttr_repeat_faults/confirm", json={"met": drop >= 20})
        return (f"MTTR {b['mttr_hours']} h -> {now['mttr_hours']} h ({drop}% lower); "
                f"repeat stops {b['repeat_faults']} -> {now['repeat_faults']}")

    def s_pdfs(self):
        a = self.get(f"/pilots/{self.ids['pilot']}/report.pdf")
        b = self.get(f"/plans/{self.ids['plan']}/results.pdf")
        self.check(a[:4] == b"%PDF" and b[:4] == b"%PDF", "reports are not PDFs")
        self.numbers["pdfs"] = {"pilot_report": a, "plan_results": b}
        return f"{len(a)} + {len(b)} bytes"

    def s_end(self):
        self.clock.set(self.at(31, 9))
        detail = self.s_cmms("maximo_wo_export_2027-02-03.csv")
        self.post(f"/plans/{self.ids['plan']}/status", json={"status": "ended"})
        self._call("PATCH", f"/pilots/{self.ids['pilot']}", json={"status": "closed"})
        return detail

    def s_case_study(self):
        pv = self.get(f"/plans/{self.ids['plan']}/case-study/preview")
        shown = {m["key"]: m for m in pv["shown"]}
        self.numbers["case_study"] = {"shown": shown, "excluded": pv["excluded"]}
        if self.clock.simulated:     # live: the plan clock started at sign-off today, so its windows hold no data yet
            self.check(shown, f"no measured result to show: excluded {pv['excluded']}")
        parts = [f"{m['label']}" for m in pv["shown"]]
        d = self.post(f"/plans/{self.ids['plan']}/case-studies", json={
            "title": "Stops on a bottling line fixed faster", "anonymized_label": "A bottling plant in the Midwest",
            "summary": "Racklore put the manuals, the PLC project and past work orders in one place for the line."})
        self.ids["study"] = d["id"]
        return "shown: " + ", ".join(parts)

    def s_approval_link(self):
        sent = self.post(f"/case-studies/{self.ids['study']}/send",
                         json={"contact_name": "Morgan Plant Manager", "contact_email": "pm@lakeside.example"})
        view = self.get(f"/public/case-study-approvals/{sent['token']}")
        self.check(view["metrics"], "the approval page shows no metrics")
        self.check("Lakeside" not in json.dumps(view), "anonymized study names the plant")
        return f"link /case-study-approvals/<token>, {len(view['metrics'])} metrics"

    # -- report --
    def table(self) -> str:
        w = max(len(s.name) for s in self.steps)
        lines = [f"{'#':>2}  {'Result':<6} {'Day':<9} {'Step':<{w}}  Detail"]
        for s in self.steps:
            lines.append(f"{s.n:>2}  {s.status.upper():<6} {s.day:<9} {s.name:<{w}}  {s.detail}")
        return "\n".join(lines)

    def markdown(self, api: str) -> str:
        p = self.plant
        ok = all(s.status != "fail" for s in self.steps)
        out = [f"# Pilot rehearsal: {p.spec['plant']}, {p.spec['line']}", "",
               f"- Result: **{'PASS' if ok else 'FAIL'}** ({sum(s.status == 'pass' for s in self.steps)} pass, "
               f"{sum(s.status == 'fail' for s in self.steps)} fail, {sum(s.status == 'skip' for s in self.steps)} skip)",
               f"- API: {api}", f"- Clock: {'simulated' if self.clock.simulated else 'live server'}; day 1 = {p.day1}",
               f"- Run: {self.tag}", "", "| # | Result | Day | Step | Detail |", "|---|---|---|---|---|"]
        for s in self.steps:
            out.append(f"| {s.n} | {s.status} | {s.day} | {s.name} | {s.detail.replace('|', '/')} |")
        out += ["", "## Hand calculation (docs/runbooks/pilot-rehearsal.md)", "",
                "| Window | Stops | Minutes | MTTR (h) | Repeat stops |", "|---|---|---|---|---|"]
        want = expected(p, self.report_through)
        last = (self.report_through or p.day(p.spec["report_day"]))
        for k, label in (("baseline", "30 days before the pilot"), ("pilot", f"pilot day 1 to {last}")):
            v = want[k]
            out.append(f"| {label} | {v['stops']} | {v['minutes']} | {v['mttr_hours']} | {v['repeat_faults']} |")
        t = self.numbers.get("tracker")
        if t:
            out += ["", "## As the API reported it", "", "| Measure | Baseline | Now | Change |", "|---|---|---|---|"]
            for c in t["compare"].values():
                out.append(f"| {c['label']} | {c['baseline']} | {c['now']} | {c['change']} |")
        cs = self.numbers.get("case_study")
        if cs:
            out += ["", "Case study preview (brief 136): " + "; ".join(
                f"{m['label']} {m['before']} -> {m['after']}" if m.get("before") is not None else f"{m['label']} {m['value']}"
                for m in cs["shown"].values()) + "."]
            out += [f"Left out: {e['key']} ({e['reason']})" for e in cs["excluded"]]
        return "\n".join(out) + "\n"


# ---- CLI -----------------------------------------------------------------------------------------------------

def _client(api: str):
    import httpx

    headers = {"X-Request-ID": f"rehearsal-{uuid.uuid4().hex[:12]}"}
    if os.environ.get("RACKLORE_API_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["RACKLORE_API_TOKEN"]
    elif os.environ.get("RACKLORE_API_KEY"):
        headers["X-API-Key"] = os.environ["RACKLORE_API_KEY"]
    return httpx.Client(base_url=api.rstrip("/"), headers=headers, timeout=60.0)


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--api", required=True, help="API base URL, e.g. http://localhost:8000")
    ap.add_argument("--report", default=REPORT, help=f"where to write the markdown report (default {REPORT})")
    args = ap.parse_args(argv)
    spec_day1 = load_plant().day1
    today = datetime.now(timezone.utc).date()
    shift = (today - timedelta(days=30) - spec_day1).days          # live clock: the 30 days are over, today is day 31
    r = Rehearsal(http=_client(args.api), plant=load_plant(shift_days=shift), shift_days=shift)
    ok = r.run()
    print()
    print(r.table())
    Path(args.report).write_text(r.markdown(args.api), encoding="utf-8")
    print(f"\n{'PASS' if ok else 'FAIL'}: wrote {args.report}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
