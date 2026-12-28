"""rules.line_health (brief 107): every report section, the KPIs and the fixed headline templates.

Synthetic data only. Every number the report shows must cite the rows it came from.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from rules import line_health as lh

AS_OF = date(2026, 12, 8)
T0 = datetime(2026, 12, 8, tzinfo=timezone.utc)


def days_ago(n: float) -> datetime:
    return T0 - timedelta(days=n)


M = {
    "fill": lh.MachineIn(id="m-fill", name="Filler", pm_tasks=0, manuals=1, fault_codes=12),
    "cap": lh.MachineIn(id="m-cap", name="Capper", pm_tasks=3, manuals=0, fault_codes=0),
    "lab": lh.MachineIn(id="m-lab", name="Labeller", pm_tasks=1, manuals=2, fault_codes=4),
}


def part(dev, machine, cat, status, spares, source="https://example.test/lc"):
    m = M[machine]
    return lh.PartIn(device_id=dev, machine_id=m.id, machine=m.name, device_name=dev.upper(), catalog_number=cat,
                     lifecycle_status=status, lifecycle_source=None if status == "unknown" else source,
                     spares_on_shelf=spares)


def wo(id_, machine, opened_days_ago, *, code=None, desc=None, minutes=None, type_="corrective", repair_h=None):
    m = M.get(machine)
    opened = days_ago(opened_days_ago)
    return lh.WorkOrderIn(id=id_, machine_id=m.id if m else None, machine=m.name if m else machine,
                          opened_at=opened, closed_at=opened + timedelta(hours=repair_h) if repair_h else None,
                          failure_code=code, description=desc, downtime_minutes=minutes, type=type_)


PARTS = (
    part("d1", "fill", "1756-ENBT", "discontinued", 0),
    part("d2", "fill", "1756-L61", "end_of_life", 2),
    part("d3", "cap", "6ES7 315-2AG10-0AB0", "discontinued", 0),
    part("d4", "cap", "1756-IB16", "active", 0),
    part("d5", "lab", "FX3U-32M", "unknown", None),
)

ORDERS = (
    wo("w1", "fill", 5, code="E-101", minutes=120, repair_h=2),
    wo("w2", "fill", 20, code="e101", minutes=60, repair_h=1),            # same code, normalised
    wo("w3", "fill", 40, code="E-101", minutes=30, repair_h=0.5),
    wo("w4", "cap", 3, desc="Torque head  jam", minutes=90, repair_h=1.5),
    wo("w5", "cap", 10, desc="torque head jam", minutes=None),           # no downtime recorded
    wo("w6", "lab", 7, code="L-9", minutes=45, repair_h=1),                # one-off: not a repeat
    wo("w7", "fill", 100, code="E-101", minutes=600),                     # outside 90 days
    wo("w8", "fill", 2, code="E-101", minutes=999, type_="preventive"),   # PM: never a failure
)


def inputs(**kw):
    base = dict(line="Filler line 1", machines=tuple(M.values()), parts=PARTS, work_orders=ORDERS,
                cost_per_hour=25_000.0, cost_source="Plant finance, 2026 budget", as_of=AS_OF,
                provided=frozenset(lh.INPUTS))
    base.update(kw)
    return lh.LineHealthInputs(**base)


# ---- obsolete parts -------------------------------------------------------------------------

def test_obsolete_parts_count_and_no_spare_with_citations():
    r = lh.line_health(inputs())
    o = r.obsolete
    assert (o.installed, o.no_spare, o.spares_checked) == (3, 2, True)
    assert [x.device_id for x in o.rows] == ["d3", "d1", "d2"]                  # no spare first, then machine
    assert o.rows[0].evidence == ("device:d3",)
    assert o.rows[0].lifecycle_source == "https://example.test/lc"
    assert set(o.evidence) == {"device:d1", "device:d2", "device:d3"}
    assert set(o.no_spare_evidence) == {"device:d1", "device:d3"}


def test_unknown_is_never_counted_as_safe_or_obsolete():
    r = lh.line_health(inputs())
    assert r.obsolete.unknown == 1 and r.obsolete.unknown_evidence == ("device:d5",)
    assert "d5" not in [x.device_id for x in r.obsolete.rows]


def test_without_a_spares_list_no_spare_is_not_claimed():
    parts = tuple(lh.PartIn(**{**p.__dict__, "spares_on_shelf": None}) for p in PARTS)
    r = lh.line_health(inputs(parts=parts, provided=frozenset(lh.INPUTS) - {"spares"}))
    assert r.obsolete.spares_checked is False and r.obsolete.no_spare is None
    assert "spares" in r.missing


# ---- repeat faults --------------------------------------------------------------------------

def test_repeat_faults_last_90_days_hours_and_cost():
    r = lh.line_health(inputs())
    f = r.faults
    assert (f.window_days, f.since, f.until) == (90, date(2026, 9, 9), AS_OF)
    keys = [(x.machine, x.fault) for x in f.rows]
    assert keys == [("Filler", "E101"), ("Capper", "torque head jam")]
    fill = f.rows[0]
    assert fill.occurrences == 3 and fill.hours_lost == 3.5 and fill.cost == 87_500
    assert fill.evidence == ("work_order:w3", "work_order:w2", "work_order:w1")    # oldest first
    cap = f.rows[1]
    assert cap.occurrences == 2 and cap.hours_lost == 1.5 and cap.cost == 37_500
    assert cap.without_downtime == 1
    assert (f.total_hours, f.total_cost) == (5.0, 125_000)
    assert set(f.evidence) == {"work_order:w1", "work_order:w2", "work_order:w3", "work_order:w4", "work_order:w5"}


def test_unmatched_work_orders_group_by_asset_label():
    orders = (wo("u1", "Ghost press", 1, code="X1", minutes=60), wo("u2", "Ghost press", 2, code="X1", minutes=60))
    r = lh.line_health(inputs(work_orders=orders))
    assert [(x.machine_id, x.machine, x.occurrences) for x in r.faults.rows] == [(None, "Ghost press", 2)]


def test_cost_uses_the_lines_rate():
    r = lh.line_health(inputs(cost_per_hour=10_000.0))
    assert r.faults.rows[0].cost == 35_000 and r.faults.total_cost == 50_000


# ---- PM and knowledge gaps --------------------------------------------------------------------

def test_pm_gaps_are_machines_with_failures_and_no_pm_plan():
    r = lh.line_health(inputs())
    assert [(g.machine, g.failures) for g in r.pm_gaps] == [("Filler", 3)]
    assert r.pm_gaps[0].evidence == ("machine:m-fill", "work_order:w3", "work_order:w2", "work_order:w1")


def test_knowledge_gaps_list_what_is_missing():
    r = lh.line_health(inputs())
    assert [(g.machine, g.missing) for g in r.knowledge_gaps] == [("Capper", ("manual", "fault_codes"))]
    assert r.knowledge_gaps[0].evidence == ("machine:m-cap",)


# ---- KPIs -----------------------------------------------------------------------------------

def test_kpis_downtime_mttr_repeat_faults():
    k = lh.compute_kpis(ORDERS, since=date(2026, 9, 9), until=AS_OF)
    assert k.failures == 6
    assert k.downtime_hours == 5.75              # 120+60+30+90+45 minutes
    assert k.mttr_hours == 1.15                  # time to repair = 5.75 h over the 5 orders that can be timed
    assert k.repeat_faults == 2
    empty = lh.compute_kpis((), since=date(2026, 9, 9), until=AS_OF)
    assert (empty.failures, empty.downtime_hours, empty.mttr_hours, empty.repeat_faults) == (0, 0.0, None, 0)


# ---- headline: fixed templates only ---------------------------------------------------------

def test_headline_parts_and_faults():
    h = lh.line_health(inputs()).headline
    assert h.template_id == "obsolete_no_spare_and_faults"
    assert h.text == ("2 discontinued or end-of-life parts with no spare on a line that costs $25K an hour, "
                      "and repeat faults cost 5 hours ($125K) in the last 90 days.")
    assert h.text == lh.HEADLINE_TEMPLATES[h.template_id].format(**h.values)


def test_headline_singular_and_parts_only():
    parts = (part("d1", "fill", "1756-ENBT", "discontinued", 0),)
    h = lh.line_health(inputs(parts=parts, work_orders=())).headline
    assert h.template_id == "obsolete_no_spare"
    assert h.text == "1 discontinued or end-of-life part with no spare on a line that costs $25K an hour."


def test_headline_spares_not_checked():
    parts = (part("d1", "fill", "1756-ENBT", "discontinued", None), part("d2", "fill", "1756-L61", "end_of_life", None))
    h = lh.line_health(inputs(parts=parts, work_orders=(), provided=frozenset({"plc"}))).headline
    assert h.template_id == "obsolete_spares_unchecked"
    assert h.text == ("2 discontinued or end-of-life parts installed on a line that costs $25K an hour. "
                      "Add the spares list to see which have no spare.")


def test_headline_faults_only_and_nothing_and_no_data():
    h = lh.line_health(inputs(parts=())).headline
    assert h.template_id == "repeat_faults"
    assert h.text == "Repeat faults cost 5 hours ($125K) in the last 90 days on a line that costs $25K an hour."
    h = lh.line_health(inputs(parts=(part("d4", "cap", "1756-IB16", "active", 0),), work_orders=())).headline
    assert h.template_id == "nothing_found"
    h = lh.line_health(inputs(parts=(), work_orders=(), provided=frozenset())).headline
    assert h.template_id == "no_data"
    for tid, h_ in (("no_data", h),):
        assert h_.text == lh.HEADLINE_TEMPLATES[tid].format(**h_.values)


@pytest.mark.parametrize("value,text", [
    (25_000, "$25K"), (125_000, "$125K"), (87_500, "$87.5K"), (1_250_000, "$1.25M"), (950, "$950"),
    (0, "$0"), (2_000_000, "$2M"),
])
def test_money_format(value, text):
    assert lh.format_money(value) == text


@pytest.mark.parametrize("value,text", [(5.0, "5"), (3.5, "3.5"), (1.25, "1.3"), (0.0, "0")])
def test_hours_format(value, text):
    assert lh.format_hours(value) == text


# ---- determinism and inputs -----------------------------------------------------------------

def test_same_inputs_same_report_regardless_of_order():
    a = lh.line_health(inputs())
    b = lh.line_health(inputs(parts=tuple(reversed(PARTS)), work_orders=tuple(reversed(ORDERS)),
                              machines=tuple(reversed(tuple(M.values())))))
    assert a == b
    assert a.to_dict() == b.to_dict()


def test_missing_inputs_are_listed_in_card_order():
    r = lh.line_health(inputs(provided=frozenset({"plc", "work_orders"})))
    assert r.missing == ("robot_hmi", "manuals", "spares")


def test_bad_inputs_are_rejected():
    with pytest.raises(ValueError):
        lh.line_health(inputs(cost_per_hour=-1.0))
    with pytest.raises(ValueError):
        lh.line_health(inputs(provided=frozenset({"plc", "telepathy"})))


def test_citations_name_the_method():
    r = lh.line_health(inputs())
    assert r.method_version == lh.METHOD_VERSION
    assert any("90 days" in p for p in r.method)
    assert all("compatible" not in p.lower() or "never" in p.lower() for p in r.method)


# ---- brief 118: repeat faults without failure codes, the failure-code map, short history ----------------

FREE_TEXT = (
    wo("t1", "fill", 2, desc="SRVO-062 BZAL alarm, replaced batteries", minutes=120),
    wo("t2", "fill", 24, desc="srvo 062 battery alarm on rbt", minutes=90),
    wo("t3", "cap", 6, desc="Comms loss to capper HMI", minutes=45),
    wo("t4", "cap", 18, desc="lost comms - capper hmi", minutes=60),
    wo("t5", "cap", 41, desc="Communication lost capper HMI", minutes=30),
    wo("t6", "lab", 3, desc="Label web break", minutes=15),
)


def _report(orders, **kw):
    return lh.line_health(lh.LineHealthInputs(
        line="Line 2", machines=tuple(M.values()), parts=(), work_orders=orders, cost_per_hour=25_000,
        cost_source="test", as_of=AS_OF, provided=frozenset({"work_orders"}), **kw))


def test_free_text_repeats_group_by_code_in_text_and_by_similar_wording():
    r = _report(FREE_TEXT)
    rows = {(x.machine, x.fault): x for x in r.faults.rows}
    assert set(rows) == {("Filler", "SRVO-062"), ("Capper", "comms loss hmi")}
    srvo, comms = rows[("Filler", "SRVO-062")], rows[("Capper", "comms loss hmi")]
    assert (srvo.by, srvo.basis, srvo.occurrences, srvo.hours_lost, srvo.cost) == (
        "failure_code", "fault_code_in_text", 2, 3.5, 87_500)
    assert (comms.by, comms.basis, comms.occurrences, comms.hours_lost, comms.cost) == (
        "description", "description", 3, 2.25, 56_250)
    assert comms.suggested_code == "COMMS-LOSS-HMI" and srvo.suggested_code is None
    assert comms.evidence == ("work_order:t5", "work_order:t4", "work_order:t3")
    assert r.kpis.repeat_faults == 2
    assert r.faults.total_hours == 5.75 and r.headline.template_id == "repeat_faults"


def test_confirmed_failure_code_map_applies():
    from rules.repeat_faults import CodeMapEntry

    r = _report(FREE_TEXT, fault_map=(CodeMapEntry("comms hmi loss", "HMI-COMMS"),))
    comms = next(x for x in r.faults.rows if x.machine == "Capper")
    assert (comms.fault, comms.label, comms.by, comms.basis) == ("HMICOMMS", "HMI-COMMS", "failure_code",
                                                                 "failure_code_map")


def test_history_short_full_and_unknown():
    short = _report(FREE_TEXT, history_from=date(2026, 10, 5)).history
    assert (short.days, short.enough, short.template_id) == (64, False, "short")
    assert short.text == ("The work-order history covers 64 days before 2026-12-08 (from 2026-10-05); a full "
                          "baseline needs 90. The report uses those 64 days.")
    full = _report(FREE_TEXT, history_from=date(2026, 8, 1)).history
    assert (full.days, full.enough, full.template_id) == (129, True, "full")
    assert _report(FREE_TEXT).history is None                     # brief 107's callers: unchanged
    none = lh.history_note(date(2026, 12, 9), AS_OF)
    assert (none.days, none.template_id) == (0, "none")
    assert lh.history_note(date(2026, 12, 7), AS_OF).text.startswith("The work-order history covers 1 day ")
    assert _report(FREE_TEXT, history_from=date(2026, 10, 5)).to_dict()["history"]["days"] == 64


def test_hours_count_an_overlap_once_and_time_an_order_with_no_minutes():
    """Brief 364: one machine, two orders 30 minutes into each other (60 + 60) and one closed after 2 h with none."""
    at = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)

    def order(i, start, closed=None, minutes=None):
        return lh.WorkOrderIn(id=i, machine_id="m1", machine="Capper", opened_at=at + timedelta(minutes=start),
                              closed_at=None if closed is None else at + timedelta(minutes=closed),
                              failure_code="F1", description=None, downtime_minutes=minutes, type="corrective")

    orders = [order("a", 0, minutes=60), order("b", 30, minutes=60), order("c", 200, closed=320)]
    k = lh.compute_kpis(orders, since=date(2026, 11, 1), until=date(2026, 12, 8))
    assert (k.downtime_hours, k.mttr_hours, k.failures) == (3.5, 1.17, 3)       # 90 + 120 minutes over 3 stops

