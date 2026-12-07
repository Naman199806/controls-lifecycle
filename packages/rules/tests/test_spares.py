"""Spares recommendations: a deterministic on-shelf target per catalog number, with cited reasons."""
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from rules import FailureHistory, RuleDataError
from rules.spares import (
    POLICY_FILE, InstalledUnit, ShelfStock, default_spares_policy, load_spares_policy, recommend_spares,
)

AS_OF = date(2026, 12, 7)
SRC = "https://vendor.example/lifecycle/1756-L61"


def unit(i=0, cat="1756-L61/B", crit=3, status="active", url=SRC, ltb=None, machine=None, failures=None,
         vendor="Rockwell Automation"):
    return InstalledUnit(device_id=f"dev-{cat}-{i}", raw_catalog_number=cat, vendor=vendor,
                         machine_id=machine or f"m{i}", criticality=crit, lifecycle_status=status,
                         lifecycle_source_url=url, last_time_buy=ltb, failures=failures)


def units(n, **kw):
    return [unit(i, **kw) for i in range(n)]


def shelf(cat="1756-L61/B", qty=1, mfr="Rockwell Automation", desc=None):
    return ShelfStock(raw_catalog_number=cat, quantity=qty, manufacturer=mfr, description=desc)


def one(us, sh=(), **kw):
    report = recommend_spares(us, list(sh), as_of=AS_OF, **kw)
    assert len(report.items) == 1
    return report.items[0]


# ---- policy file -------------------------------------------------------------------------------

def test_policy_is_versioned():
    p = default_spares_policy()
    assert p.version == "spares-1.0.0"
    assert POLICY_FILE.name == "spares_policy.yml"


def test_bad_policy_file(tmp_path: Path):
    bad = tmp_path / "p.yml"
    bad.write_text("version: x\nbase_target: nope\n", encoding="utf-8")
    with pytest.raises(RuleDataError):
        load_spares_policy(bad)


def test_policy_missing_keys(tmp_path: Path):
    text = POLICY_FILE.read_text(encoding="utf-8").replace("  discontinued: 2\n", "")
    p = tmp_path / "p.yml"
    p.write_text(text, encoding="utf-8")
    with pytest.raises(RuleDataError, match="discontinued"):
        load_spares_policy(p)


# ---- target quantity ---------------------------------------------------------------------------

@pytest.mark.parametrize("installed,target", [(1, 1), (9, 1), (10, 2), (25, 3), (60, 4)])
def test_base_target_from_installed_quantity(installed, target):
    r = one(units(installed))
    assert r.installed_qty == installed and r.target_qty == target
    assert r.machines == installed


@pytest.mark.parametrize("crit,target", [(1, 2), (3, 2), (4, 3), (5, 3)])
def test_criticality_raises_target(crit, target):
    # 10 installed: base 2; the highest criticality among the machines counts
    us = units(9, crit=1) + [unit(9, crit=crit)]
    assert one(us).target_qty == target


@pytest.mark.parametrize("status,target", [
    ("active", 2), ("active_mature", 2), ("end_of_life", 3), ("discontinued", 4), ("unknown", 2), (None, 2),
])
def test_lifecycle_raises_target(status, target):
    assert one(units(10, status=status)).target_qty == target


@pytest.mark.parametrize("n,target", [(0, 2), (1, 3), (2, 3), (3, 4), (7, 4)])
def test_failure_history_raises_target(n, target):
    cites = [f"wo.csv row {i + 2} (WO-{i})" for i in range(n)]
    fh = FailureHistory(failures=n, downtime_minutes=0, citations=cites)
    us = units(9) + [unit(9, failures=fh)]
    r = one(us)
    assert r.failures == n and r.target_qty == target
    if n:
        reason = next(x for x in r.reasons if "failure work order" in x)
        assert "wo.csv row 2 (WO-0)" in reason


def test_failures_summed_across_devices_and_citations_capped():
    fh = [FailureHistory(failures=2, downtime_minutes=0, citations=[f"wo.csv row {i}{j} (WO-{i}{j})" for j in range(2)])
          for i in range(4)]
    r = one([unit(i, failures=fh[i]) for i in range(4)])
    assert r.failures == 8
    reason = next(x for x in r.reasons if "failure work order" in x)
    assert "and 3 more" in reason


def test_target_capped_per_installed_unit():
    # one installed, criticality 5, discontinued, 3 failures: 1 + 1 + 2 + 2 = 6, capped at 2 x 1
    fh = FailureHistory(failures=3, downtime_minutes=0, citations=["wo.csv row 2 (WO-1)"])
    r = one([unit(crit=5, status="discontinued", failures=fh)])
    assert r.target_qty == 2
    assert any(x.startswith("capped at 2") for x in r.reasons)


# ---- shelf count -------------------------------------------------------------------------------

def test_exact_matches_count_and_shortfall():
    r = one(units(10), [shelf(qty=1), shelf("1756-l61 / b", qty=1)])
    assert r.on_shelf == 2 and r.target_qty == 2 and r.shortfall == 0
    assert r.priority == "covered" and r.priority_points == 0


def test_series_mismatch_counts_as_zero():
    r = one(units(10), [shelf("1756-L61/A", qty=5)])
    assert r.on_shelf == 0 and r.mismatch_on_shelf == 5 and r.shortfall == 2
    reason = next(x for x in r.reasons if "series A" in x)
    assert "counted as zero" in reason


def test_other_vendor_stock_is_not_a_spare():
    r = one(units(2), [shelf(qty=3, mfr="Siemens")])
    assert r.on_shelf == 0 and r.shortfall == 1


def test_stock_for_parts_not_installed_is_ignored():
    report = recommend_spares(units(2), [shelf("1756-IB16/A", qty=4)], as_of=AS_OF)
    assert [i.catalog_number for i in report.items] == ["1756-L61/B"]
    assert report.totals.on_shelf == 0


# ---- priority ----------------------------------------------------------------------------------

def test_priority_points_and_bands():
    low = one(units(2, crit=1), [shelf(qty=0)])           # crit 0 + nothing on shelf 20 = 20 -> low
    assert (low.priority, low.priority_points) == ("low", 20)
    med = one(units(2, crit=3))                            # 10 + 20 = 30 -> medium
    assert (med.priority, med.priority_points) == ("medium", 30)
    part = one(units(10, crit=4), [shelf(qty=1)])          # 20 + partial shelf 10 = 30 -> medium
    assert (part.priority, part.priority_points, part.shortfall) == ("medium", 30, 2)
    high = one(units(10, crit=4, status="end_of_life"), [shelf(qty=1)])  # 20 + 20 + 10 = 50 -> high
    assert (high.priority, high.priority_points) == ("high", 50)
    crit = one(units(2, crit=5, status="discontinued"))    # 30 + 30 + 20 = 80 -> critical
    assert (crit.priority, crit.priority_points) == ("critical", 80)


def test_sorted_by_priority_then_shortfall_with_totals():
    us = (units(2, cat="1756-EN2T/D", crit=1)
          + units(2, cat="1756-L61/B", crit=5, status="discontinued")
          + units(30, cat="1756-IB16/A", crit=4, status="end_of_life")
          + units(1, cat="1756-OB16E/A"))
    sh = [shelf("1756-OB16E/A", qty=1), shelf("1756-IB16/A", qty=1)]
    report = recommend_spares(us, sh, as_of=AS_OF)
    assert [i.catalog_number for i in report.items] == ["1756-L61/B", "1756-IB16/A", "1756-EN2T/D", "1756-OB16E/A"]
    assert [i.priority for i in report.items] == ["critical", "high", "low", "covered"]
    t = report.totals
    assert t.lines == 4 and t.installed == 35 and t.on_shelf == 2
    assert t.target == sum(i.target_qty for i in report.items)
    assert t.shortfall == sum(i.shortfall for i in report.items)
    assert t.by_priority == {"critical": 1, "high": 1, "medium": 0, "low": 1, "covered": 1}
    assert report.policy_version == "spares-1.0.0" and report.as_of == AS_OF


# ---- lifecycle actions ---------------------------------------------------------------------------

def test_discontinued_says_buy_remaining_or_migrate_and_links_migration_plan():
    r = one(units(3, status="discontinued"))
    assert r.action == "Buy remaining stock or plan migration"
    assert r.migration_device_id == "dev-1756-L61/B-0"
    assert any(SRC in x and "discontinued" in x for x in r.reasons)


def test_active_part_has_no_migration_link():
    r = one(units(3))
    assert r.migration_device_id is None and r.action == "Buy 1"


def test_last_time_buy_within_window_adds_urgency():
    soon = one(units(2, status="end_of_life", ltb=date(2027, 3, 1)))
    later = one(units(2, status="end_of_life", ltb=date(2028, 6, 1)))
    assert soon.priority_points == later.priority_points + 25
    assert soon.action == "Buy 2 before the last-time-buy date 2027-03-01"
    assert any("last-time-buy date 2027-03-01 is in 84 days" in x for x in soon.reasons)
    assert soon.last_time_buy == date(2027, 3, 1)


def test_last_time_buy_passed():
    r = one(units(2, status="end_of_life", ltb=date(2026, 1, 1)))
    assert r.action == "Last-time-buy date passed: buy remaining stock or plan migration"
    assert r.migration_device_id is not None
    assert any("passed on 2026-01-01" in x for x in r.reasons)


def test_covered_part_has_no_buy_action():
    r = one(units(1, status="discontinued"), [shelf(qty=5)])
    assert r.shortfall == 0 and r.action == "Covered" and r.priority == "covered"


def test_never_recommends_a_substitute():
    r = one(units(2, status="discontinued"), [shelf("1756-L61/A", qty=3), shelf("1756-L71/B", qty=3)])
    dumped = r.model_dump()
    assert not {k for k in dumped if "substitute" in k or "replacement" in k or "successor" in k}
    text = " ".join(r.reasons) + r.action
    assert "1756-L71" not in text and "compatible" not in text.replace("compatibility", "")


# ---- reasons and inputs ------------------------------------------------------------------------

def test_every_reason_is_cited():
    fh = FailureHistory(failures=1, downtime_minutes=0, citations=["wo.csv row 2 (WO-1)"])
    r = one(units(9, crit=5, status="end_of_life", ltb=date(2027, 1, 1)) + [unit(9, failures=fh)],
            [shelf("1756-L61/A", qty=1)])
    assert len(r.reasons) >= 6
    assert all("(source:" in x for x in r.reasons), r.reasons


def test_unknown_lifecycle_cites_missing_record():
    r = one(units(1, status=None, url=None))
    assert r.lifecycle_status == "unknown"
    assert any("no confirmed lifecycle record" in x for x in r.reasons)


def test_description_comes_from_shelf_row():
    r = one(units(1), [shelf(qty=0, desc="ControlLogix 5561 controller")])
    assert r.description == "ControlLogix 5561 controller"


def test_lifecycle_takes_the_worst_status_seen():
    us = [unit(0, status="active"), unit(1, status="discontinued", url=SRC + "/b")]
    r = one(us)
    assert r.lifecycle_status == "discontinued" and r.lifecycle_source_url == SRC + "/b"


def test_machines_counted_once():
    r = one([unit(0, machine="press"), unit(1, machine="press"), unit(2, machine="saw")])
    assert r.installed_qty == 3 and r.machines == 2


def test_deterministic():
    us = units(12, crit=4, status="end_of_life") + units(3, cat="1756-EN2T/D")
    a = recommend_spares(us, [shelf(qty=1)], as_of=AS_OF).model_dump()
    b = recommend_spares(list(reversed(us)), [shelf(qty=1)], as_of=AS_OF).model_dump()
    assert a == b


def test_as_of_accepts_datetime():
    r = recommend_spares(units(1, ltb=date(2027, 1, 6)), [], as_of=datetime(2026, 12, 7, 23, tzinfo=timezone.utc))
    assert r.as_of == AS_OF


@pytest.mark.parametrize("bad", [
    {"crit": 0}, {"crit": 6}, {"status": "obsolete-ish"},
])
def test_rejects_bad_unit(bad):
    with pytest.raises(ValueError):
        recommend_spares([unit(**bad)], [], as_of=AS_OF)


def test_rejects_negative_shelf_quantity():
    with pytest.raises(ValueError):
        recommend_spares(units(1), [shelf(qty=-1)], as_of=AS_OF)


def test_empty_installed_base():
    report = recommend_spares([], [shelf()], as_of=AS_OF)
    assert report.items == [] and report.totals.lines == 0 and report.totals.shortfall == 0


def test_criticality_unknown_defaults_to_neutral():
    r = one([unit(crit=None)])
    assert r.max_criticality is None and r.priority_points == 10 + 20
