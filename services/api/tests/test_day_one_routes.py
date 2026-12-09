"""Day-one routes (brief 118) without a database: scopes, the route list, and the day-one builder on the
ugly synthetic fixtures with hand-checked numbers."""
from __future__ import annotations

import uuid
from datetime import date
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from v3_harness import make_client, principal

from api.core.auth import get_authenticator
from api.core.errors import install_error_handlers
from api.routes import day_one

ROOT = Path(__file__).resolve().parents[3]
FIX = ROOT / "tests" / "fixtures" / "messy"
L5X = ROOT / "packages" / "parser" / "tests" / "fixtures" / "sample_controller.L5X"
ID = str(uuid.uuid4())
TODAY = date(2026, 12, 8)

ROUTES = [
    ("post", f"/lines/{ID}/day-one", "ingest:write"),
    ("get", f"/lines/{ID}/machine-aliases", "plant:read"),
    ("post", f"/lines/{ID}/machine-aliases", "review:write"),
    ("delete", f"/machine-aliases/{ID}", "review:write"),
    ("get", "/failure-codes", "plant:read"),
    ("post", "/failure-codes", "review:write"),
    ("post", f"/failure-codes/{ID}/confirm", "review:write"),
    ("delete", f"/failure-codes/{ID}", "review:write"),
]


@pytest.mark.parametrize("method,path,scope", ROUTES)
def test_each_route_needs_its_scope(method, path, scope):
    app = FastAPI()
    install_error_handlers(app)
    app.include_router(day_one.router)
    others = frozenset({"plant:read", "plant:write", "review:read", "review:write", "ingest:write"}) - {scope}

    class Stub:
        def require(self, need):
            async def dep(request):
                p = principal(scopes=others)
                if not p.has_scope(need):
                    raise HTTPException(403, "Not allowed to perform this action")
                yield p
            return dep

    app.dependency_overrides[get_authenticator] = lambda: Stub()
    c = TestClient(app, raise_server_exceptions=False)
    body = {"json": {}} if method == "post" and "day-one" not in path else {}
    assert getattr(c, method)(path, **body).status_code == 403, path


def test_every_route_is_listed_above():
    listed = {(m.upper(), p.replace(ID, "{x}")) for m, p, _ in ROUTES}
    have = set()
    for r in day_one.router.routes:
        for m in r.methods:
            path = r.path
            for name in ("line_id", "alias_id", "entry_id"):
                path = path.replace("{" + name + "}", "{x}")
            have.add((m, path))
    assert have == listed


def test_bad_inputs_are_refused_before_any_database_call():
    c, _ = make_client(day_one.router)
    assert c.post(f"/lines/{ID}/machine-aliases", json={"raw_name": "", "machine_id": ID}).status_code == 422
    assert c.post("/failure-codes", json={"pattern": "x", "code": "X" * 41}).status_code == 422
    assert c.get("/failure-codes", params={"source": "maybe"}).status_code == 422
    # an unreadable export is a clean 422 with a code, never a stack trace
    r = c.post(f"/lines/{ID}/day-one", files={"work_orders": ("x.csv", b"a,b\n1,2\n", "text/csv")})
    assert r.status_code == 422 and r.json()["error"]["code"] == "PARSER_WORKORDERS_INVALID"


def test_oversize_upload_is_413(monkeypatch):
    monkeypatch.setattr(day_one, "MAX_BYTES", 10)
    c, _ = make_client(day_one.router)
    r = c.post(f"/lines/{ID}/day-one", files={"work_orders": ("x.csv", b"x" * 11, "text/csv")})
    assert r.status_code == 413


# ---- the builder on the ugly fixtures --------------------------------------------------------------------

LIFECYCLE = {"1756-ENBT": "discontinued", "1756-L61": "end_of_life", "1756-IB16": "active"}
MACHINES = (("m-r4", "Robot 4"), ("m-r5", "Robot 5"), ("m-f1", "Filler 1"), ("m-c2", "Conveyor 2"))


def _build(aliases=None, code_map=(), with_spares=True):
    from parser import parse_l5x
    from parser.messy import read_messy_spares, read_messy_work_orders
    from rules import line_health as lh

    plc = parse_l5x(L5X.read_bytes())
    devices = {f"d{i}": d for i, d in enumerate(plc.devices)}
    parts = [lh.PartIn(device_id=k, machine_id="m-f1", machine="Filler 1", device_name=d.name,
                       catalog_number=d.catalog_number, lifecycle_status=LIFECYCLE.get(d.catalog_number, "unknown"),
                       lifecycle_source="https://example.test/lc" if d.catalog_number in LIFECYCLE else None,
                       spares_on_shelf=None) for k, d in devices.items()]
    orders = read_messy_work_orders((FIX / "cmms_export_ugly.csv").read_bytes(), "cmms_export_ugly.csv")
    spares = read_messy_spares((FIX / "spares_ugly.csv").read_bytes(), "spares_ugly.csv",
                               installed=[p.catalog_number for p in parts]) if with_spares else None
    return day_one.build_day_one(
        line="Line 2", as_of=TODAY, cost_per_hour=25_000, cost_source="Plant finance", provided=frozenset({"plc"}),
        machines=[lh.MachineIn(i, n) for i, n in MACHINES], parts=parts, devices=devices, orders=orders,
        spares=spares, aliases=aliases, code_map=code_map)


def test_day_one_from_the_ugly_files_hand_checked():
    d = _build()
    r = d.report
    # parts with no spare: the discontinued Ethernet bridge (0 on the shelf); the EoL CPU has "1 ea"
    assert (r.obsolete.installed, r.obsolete.no_spare, r.obsolete.unknown) == (2, 1, 2)
    assert r.obsolete.rows[0].catalog_number == "1756-ENBT" and r.obsolete.rows[0].spares_on_shelf == 0
    enbt = r.obsolete.rows[0].device_id
    assert d.spare_rows[enbt] == ["spares:r7"]                # the zero row is cited, its duplicate dropped
    # repeat faults with hours and cost at $25K an hour
    got = [(f.machine, f.label, f.basis, f.occurrences, f.hours_lost, f.cost) for f in r.faults.rows]
    assert got == [("Robot 4", "SRVO-062", "fault_code_in_text", 3, 5.0, 125_000),
                   ("Filler 1", "comms loss hmi", "description", 3, 2.25, 56_250),
                   ("Ghost Wrapper", "film break", "description", 2, 0.5, 12_500)]
    assert r.faults.rows[0].evidence == ("work_order:r8", "work_order:r7", "work_order:r6")
    assert d.labels["work_order:r6"] == "cmms_export_ugly.csv row 6, WO 10045"
    assert d.labels["spares:r7"] == "spares_ugly.csv row 7 (1756-ENBT/A, qty 0)"
    assert r.headline.text == ("1 discontinued or end-of-life part with no spare on a line that costs $25K an hour, "
                               "and repeat faults cost 7.8 hours ($193.8K) in the last 90 days.")
    # baseline: the export starts 2026-10-05, 64 days before the report date
    assert (r.history.days, r.history.enough) == (64, False)


def test_machines_applied_and_one_short_review_list():
    d = _build()
    applied = sorted((m.raw, m.machine) for m in d.matches if m.applied)
    assert applied == [("Conveyr 2", "Conveyor 2"), ("FILLER-01", "Filler 1"), ("Filler 1", "Filler 1"),
                       ("Fillr #1", "Filler 1"), ("RBT5", "Robot 5"), ("ROBOT-04", "Robot 4"), ("Rbt 4", "Robot 4"),
                       ("Robot 4", "Robot 4"), ("robot four", "Robot 4")]
    assert [(m.raw, m.status, m.impact_minutes, m.rows) for m in d.review] == [
        ("Ghost Wrapper", "none", 30, 2), ("Conv 2 infeed", "review", 0, 1)]


def test_confirmed_alias_and_code_are_reused():
    from parser.messy import normalise_machine_name

    d = _build(aliases={normalise_machine_name("Conv 2 infeed"): "m-c2"},
               code_map=[("comms hmi loss", "HMI-COMMS")])
    rows = {(f.machine, f.label): f for f in d.report.faults.rows}
    assert rows[("Conveyor 2", "F4")].occurrences == 2           # the split drive fault is now one repeat
    assert rows[("Filler 1", "HMI-COMMS")].basis == "failure_code_map"
    assert [m.raw for m in d.review] == ["Ghost Wrapper"]
    assert [s.code for s in d.suggestions] == ["FILM-BREAK"]


def test_what_more_data_would_add():
    d = _build()
    keys = [k for k, _ in d.more_data]
    assert keys == ["machines", "history", "failure_codes", "lifecycle", "spares_qty", "manuals", "robot_hmi"]
    text = dict(d.more_data)
    assert text["machines"] == ("2 machine names from the CMMS need a person to say which machine they are; "
                                "3 work orders wait on them.")
    assert text["history"] == ("The export covers 64 days before 2026-12-08. An export from 2026-09-09 on would "
                               "complete the 90-day baseline.")
    assert text["spares_qty"] == "1 spares row has no quantity and is not counted as spares on the shelf."
    # without a spares sheet the report still comes, and says what the sheet would add
    d2 = _build(with_spares=False)
    assert d2.report.obsolete.no_spare is None and ("spares", day_one.MORE_DATA["spares"]) in d2.more_data
    assert d2.report.headline.template_id == "obsolete_spares_unchecked"


def test_nothing_uploaded_still_reports():
    from rules import line_health as lh

    d = day_one.build_day_one(line="Line 2", as_of=TODAY, cost_per_hour=25_000, cost_source="x",
                              machines=[lh.MachineIn("m", "Robot 4")], parts=[], devices={}, provided=frozenset())
    assert d.report.headline.template_id == "no_data" and d.report.history is None
    assert [k for k, _ in d.more_data][:3] == ["work_orders", "plc", "spares"]


def test_out_model_cites_every_number():
    d = _build()
    out = day_one.day_one_out(d, line_id=uuid.uuid4(), plant="Synthetic Foods")
    assert out.parts.no_spare == 1 and out.faults.total_cost == 193_750
    cited = set(out.parts.no_spare_evidence) | {e for f in out.faults.rows for e in f.evidence}
    assert cited and all(e in out.labels for e in cited if e.startswith("work_order:"))
    assert out.files["work_orders"]["junk_rows"] == 7 and out.issues_total == 2
    assert out.suggestions[0].evidence == ["work_order:r11", "work_order:r10", "work_order:r9"]
