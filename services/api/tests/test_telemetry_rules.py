"""Brief 291: the ops alert rules. A site going quiet, a full buffer, clock drift and a burning error budget."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from api.core.telemetry_rules import (
    HeartbeatStore, SiteBeat, SloTracker, burn_rate, p95_seconds, site_alerts, site_status, slo_alerts, slo_summary,
    tenant_status,
)

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
T = "00000000-0000-0000-0000-0000000000a1"


def beat(age_s=10, depth=100, cap=1000, offset=0.2, site="Line 1", tenant=T):
    return SiteBeat(tenant_id=tenant, site=site, version="1.4.0", buffer_depth=depth, buffer_capacity=cap,
                    last_tag_time=NOW - timedelta(seconds=age_s), clock_offset_s=offset,
                    received_at=NOW - timedelta(seconds=age_s))


def test_a_healthy_site_raises_nothing():
    assert site_alerts(beat(), NOW) == []
    assert site_status(beat(), NOW) == "up"


def test_a_site_quiet_for_five_minutes_pages():
    assert site_alerts(beat(age_s=299), NOW) == []
    (a,) = site_alerts(beat(age_s=300), NOW)
    assert (a.kind, a.severity, a.site) == ("site_silent", "page", "Line 1")
    assert "5 min" in a.message
    assert site_status(beat(age_s=300), NOW) == "down"


def test_a_silent_site_raises_only_the_silence_not_its_stale_numbers():
    kinds = {a.kind for a in site_alerts(beat(age_s=900, depth=900, offset=30), NOW)}
    assert kinds == {"site_silent"}


def test_buffer_over_half_pages_and_exactly_half_does_not():
    assert site_alerts(beat(depth=500), NOW) == []
    (a,) = site_alerts(beat(depth=501), NOW)
    assert (a.kind, a.severity) == ("buffer_high", "page") and "50%" in a.message
    assert site_status(beat(depth=501), NOW) == "degraded"


def test_clock_off_by_more_than_two_seconds_warns_in_either_direction():
    assert site_alerts(beat(offset=2.0), NOW) == []
    assert [a.kind for a in site_alerts(beat(offset=2.1), NOW)] == ["clock_drift"]
    (a,) = site_alerts(beat(offset=-7.5), NOW)
    assert a.severity == "warn" and "ahead of" in a.message
    assert site_alerts(beat(offset=None), NOW) == []          # unknown is not drift


def test_alert_keys_are_stable_and_per_site():
    k1 = site_alerts(beat(age_s=400), NOW)[0].key
    assert k1 == site_alerts(beat(age_s=800), NOW)[0].key
    assert k1 != site_alerts(beat(age_s=400, site="Line 2"), NOW)[0].key


def test_store_keeps_the_newest_beat_per_site_and_forgets_dead_sites():
    s = HeartbeatStore()
    s.record(beat(age_s=100))
    s.record(beat(age_s=5))
    assert len(s.all()) == 1 and s.all()[0].received_at == NOW - timedelta(seconds=5)
    s.record(beat(age_s=8 * 86400, site="Gone"))
    s.forget_old(NOW)
    assert [b.site for b in s.all()] == ["Line 1"]


# ---- SLOs ---------------------------------------------------------------------------------------------------------

def feed(t: SloTracker, n, *, errors=0, slow=0, minutes_ago=0, route="/lines/{id}"):
    at = NOW - timedelta(minutes=minutes_ago)
    for i in range(n):
        t.record(route, 500 if i < errors else 200, 0.9 if errors <= i < errors + slow else 0.05, at)


def test_a_healthy_week_meets_both_objectives_and_has_budget_left():
    t = SloTracker()
    feed(t, 2000, minutes_ago=3000)
    s = slo_summary(t, NOW)
    assert s["availability"] == 1.0 and s["availability_budget_left"] == 1.0
    assert s["p95_seconds"] == 0.05 and s["latency_budget_left"] == 1.0
    assert slo_alerts(t, NOW) == []


def test_error_budget_left_falls_with_errors():
    t = SloTracker()
    feed(t, 2000, errors=5, minutes_ago=3000)                 # 0.25% errors against 0.5% allowed: half the budget
    s = slo_summary(t, NOW)
    assert abs(s["availability"] - 0.9975) < 1e-9
    assert abs(s["availability_budget_left"] - 0.5) < 1e-9


def test_p95_over_500ms_is_reported_and_spends_the_latency_budget():
    t = SloTracker()
    feed(t, 1000, slow=100, minutes_ago=3000)                 # 10% slow
    s = slo_summary(t, NOW)
    assert s["p95_seconds"] == 1.0 and s["latency_budget_left"] < 0


def test_a_burst_of_errors_right_now_pages_fast_burn():
    t = SloTracker()
    feed(t, 2000, minutes_ago=600)                            # a quiet, clean history
    feed(t, 100, errors=20, minutes_ago=2)                    # 20% 5xx in the last minutes: 40x the allowed rate
    (a,) = slo_alerts(t, NOW)
    assert (a.kind, a.severity) == ("slo_availability_burn", "page")
    assert "burning" in a.message


def test_an_old_burst_that_has_ended_does_not_page():
    t = SloTracker()
    feed(t, 100, errors=20, minutes_ago=40)                   # bad for the last hour, clean in the last 5 minutes
    feed(t, 100, minutes_ago=2)
    assert [a for a in slo_alerts(t, NOW) if a.severity == "page"] == []


def test_a_slow_steady_leak_warns_but_does_not_page():
    t = SloTracker()
    for m in range(20, 300, 10):                              # 4% errors for hours: 8x, under the 14.4x page line
        feed(t, 100, errors=4, minutes_ago=m)
    out = slo_alerts(t, NOW)
    assert [(a.kind, a.severity) for a in out] == [("slo_availability_burn", "warn")]


def test_too_little_traffic_never_alerts():
    t = SloTracker()
    feed(t, 10, errors=10, minutes_ago=1)
    assert burn_rate(10, 10, 0.005) is None and slo_alerts(t, NOW) == []


def test_latency_burn_alerts_on_its_own():
    t = SloTracker()
    feed(t, 200, slow=100, minutes_ago=2)                     # 50% slow against 5% allowed
    assert [a.kind for a in slo_alerts(t, NOW)] == ["slo_latency_burn"]


def test_probes_and_scanners_are_not_user_traffic():
    t = SloTracker()
    for route in ("/health", "/ready", "/metrics", "unmatched"):
        feed(t, 50, errors=50, route=route)
    assert slo_summary(t, NOW)["requests"] == 0


def test_errors_are_counted_per_route_template_worst_first():
    t = SloTracker()
    feed(t, 10, errors=3, route="/a/{id}")
    feed(t, 10, errors=1, route="/b")
    t.record("/c", 404, 0.01, NOW)
    rows = t.route_errors()
    assert [(r["route"], r["server_errors"], r["client_errors"]) for r in rows] == [("/a/{id}", 3, 0), ("/b", 1, 0), ("/c", 0, 1)]


def test_the_window_is_seven_days():
    t = SloTracker()
    feed(t, 50, errors=50, minutes_ago=8 * 24 * 60)
    feed(t, 50, minutes_ago=1)
    t.record("/x", 200, 0.01, NOW)                            # the new bucket prunes the old one
    assert slo_summary(t, NOW)["availability"] == 1.0


def test_p95_helper():
    assert p95_seconds([0] * 9) is None
    assert p95_seconds([95, 0, 0, 0, 5, 0, 0, 0, 0]) == 0.05
    assert p95_seconds([0, 0, 0, 0, 0, 0, 0, 0, 10]) == float("inf")


# ---- tenant status ------------------------------------------------------------------------------------------------

def test_tenant_status_is_up_degraded_or_down():
    assert tenant_status([beat()], [], NOW) == "up"
    assert tenant_status([beat(), beat(site="L2", depth=900)], [], NOW) == "degraded"
    assert tenant_status([beat(age_s=900)], [], NOW) == "down"
    assert tenant_status([beat(age_s=900), beat(site="L2")], [], NOW) == "degraded"     # one of two sites still reports
    t = SloTracker()
    feed(t, 200, errors=100, minutes_ago=1)
    assert tenant_status([beat()], slo_alerts(t, NOW), NOW) == "degraded"
