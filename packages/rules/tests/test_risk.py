import pytest
from parser import Match
from parser.core.device import Device

from rules import RuleDataError
from rules.risk import (
    RiskScore, band_for, default_risk_weights, load_risk_weights, score_device, score_machine,
)


def dev(name="ENET1", inhibited=False, firmware="6.001"):
    return Device(name=name, catalog_number="1756-ENBT", series="A", raw_catalog_number="1756-ENBT/A",
                  vendor="Rockwell Automation", firmware=firmware, parent="Local", slot=2,
                  address=None, keying="Disabled", inhibited=inhibited)


def match(kind="exact", qty=1, name="ENET1"):
    return Match(device_name=name, catalog_number="1756-ENBT", series="A", match_type=kind, qty_available=qty)


def pts(score: RiskScore, name: str) -> int:
    return next(f.points for f in score.factors if f.name == name)


@pytest.mark.parametrize("status,expected", [
    ("active", 0), ("active_mature", 10), ("end_of_life", 30), ("discontinued", 45),
    ("unknown", 15), (None, 15), ("End of Life", 30),
])
def test_lifecycle_factor(status, expected):
    s = score_device(dev(), status, match())
    assert pts(s, "lifecycle") == expected
    assert s.score == expected


@pytest.mark.parametrize("m,expected", [
    (match("exact", 2), 0), (match("exact", 0), 30), (match("series_mismatch", 0), 15),
    (match("no_spare", 0), 30), (None, 30),
])
def test_spares_factor(m, expected):
    s = score_device(dev(), "active", m)
    assert pts(s, "spares") == expected


@pytest.mark.parametrize("crit,expected", [(1, 27), (2, 36), (3, 45), (4, 54), (5, 63)])
def test_criticality_multiplier(crit, expected):
    s = score_device(dev(), "end_of_life", match("series_mismatch", 0), crit)  # subtotal 45
    assert s.score == expected
    assert pts(s, "criticality") == expected - 45


def test_criticality_out_of_range():
    with pytest.raises(ValueError):
        score_device(dev(), "active", match(), 6)


def test_unknown_status_rejected():
    with pytest.raises(ValueError):
        score_device(dev(), "obsolete-ish", match())


@pytest.mark.parametrize("years,expected", [(0, 0), (4.9, 0), (5, 8), (9.9, 8), (10, 15), (25, 15)])
def test_firmware_age(years, expected):
    s = score_device(dev(), "active", match(), firmware_age_years=years)
    assert pts(s, "firmware_age") == expected
    assert "6.001" in next(f.reason for f in s.factors if f.name == "firmware_age")


def test_firmware_age_absent_when_unknown():
    assert "firmware_age" not in [f.name for f in score_device(dev(), "active", match()).factors]


@pytest.mark.parametrize("cost,expected", [(0, 0), (9999, 0), (10000, 5), (50000, 10)])
def test_downtime_cost(cost, expected):
    assert pts(score_device(dev(), "active", match(), 3, cost), "downtime_cost") == expected


def test_inhibited_is_info_only():
    a = score_device(dev(), "discontinued", None)
    b = score_device(dev(inhibited=True), "discontinued", None)
    assert pts(b, "inhibited") == 0 and b.score == a.score


def test_cap_at_100_and_points_sum():
    s = score_device(dev(), "discontinued", None, 5, 60000, firmware_age_years=12)  # 100*1.4
    assert s.score == 100 and s.band == "critical"
    assert pts(s, "cap") == -40


@pytest.mark.parametrize("status,m,crit,cost,age", [
    ("active", match(), 1, None, None), ("end_of_life", None, 4, 12000, 6),
    ("unknown", match("series_mismatch", 0), 2, 0, 11), ("discontinued", None, 5, 99999, 30),
])
def test_every_point_explained(status, m, crit, cost, age):
    s = score_device(dev(), status, m, crit, cost, firmware_age_years=age)
    assert sum(f.points for f in s.factors) == s.score
    assert all(f.reason for f in s.factors)


@pytest.mark.parametrize("score,band", [
    (0, "low"), (24, "low"), (25, "medium"), (49, "medium"), (50, "high"), (74, "high"),
    (75, "critical"), (100, "critical"),
])
def test_band_edges(score, band):
    assert band_for(score, default_risk_weights()) == band


def test_version_recorded():
    s = score_device(dev(), "active", match())
    assert s.weights_version == default_risk_weights().version == "risk-1.0.0"
    assert score_machine([s]).weights_version == "risk-1.0.0"


def test_determinism():
    args = (dev(), "end_of_life", match("series_mismatch", 0), 4, 20000)
    a = score_device(*args, firmware_age_years=7).model_dump_json()
    b = score_device(*args, firmware_age_years=7).model_dump_json()
    assert a == b


def test_machine_rollup():
    scores = [
        score_device(dev("A"), "active", match(name="A")),                       # 0 low
        score_device(dev("B"), "active_mature", match("series_mismatch", 0, "B")),  # 25 medium
        score_device(dev("C"), "end_of_life", None, 4),                          # 72 high
        score_device(dev("D"), "discontinued", None, 5),                         # 100 critical
    ]
    m = score_machine(scores)
    assert m.max_score == 100 and m.band == "critical" and m.device_count == 4
    assert m.counts == {"low": 1, "medium": 1, "high": 1, "critical": 1}
    assert len(m.top_drivers) == 5
    assert [(d.device_name, d.factor, d.points) for d in m.top_drivers[:3]] == [
        ("D", "lifecycle", 45), ("C", "lifecycle", 30), ("C", "spares", 30)]
    assert all(d.factor not in {"criticality", "cap", "inhibited"} for d in m.top_drivers)
    assert score_machine(list(reversed(scores))) == m  # order-independent


def test_machine_empty():
    m = score_machine([])
    assert m.max_score == 0 and m.band == "low" and m.top_drivers == []


def test_machine_rejects_mixed_versions():
    s = score_device(dev(), "active", match())
    with pytest.raises(ValueError):
        score_machine([s, s.model_copy(update={"weights_version": "risk-0.9"})])


def test_bad_weights_file(tmp_path):
    p = tmp_path / "w.yaml"
    p.write_text("version: x\nlifecycle: {active: 0}\n", encoding="utf-8")
    with pytest.raises(RuleDataError):
        load_risk_weights(p)
