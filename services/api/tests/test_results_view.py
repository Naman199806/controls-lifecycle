"""Results a plant manager trusts (brief 184): the answer sentence, the per-day series, the fairness box and the PDF.
Pure functions over ``rules.impact`` plus the route with the store read stubbed. No network, no LLM."""
from __future__ import annotations

import io
from datetime import date, datetime, timedelta, timezone

import pytest
from rules import impact

from api.reports import results_view as rv

B = impact.ImpactWindow(date(2026, 10, 3), date(2026, 11, 1))
P = impact.ImpactWindow(date(2026, 11, 2), date(2026, 12, 1))


def stop(day: date, minutes: float | None, ref: str, machine="Filler", fault="JAM", hour=5):
    s = datetime(day.year, day.month, day.day, hour, tzinfo=timezone.utc)
    return impact.ImpactStop(start=s, end=None if minutes is None else s + timedelta(minutes=minutes), machine=machine,
                             fault_code=fault, ref=ref)


def stops(n_b=12, n_p=12, m_b=60.0, m_p=40.0, missing=False):
    out = [stop(B.start + timedelta(days=i * 2), m_b, f"b{i}") for i in range(n_b)]
    out += [stop(P.start + timedelta(days=i * 2), m_p, f"p{i}") for i in range(n_p)]
    if missing:
        out.append(stop(P.start + timedelta(days=1), None, "open"))
    return out


def result(**kw):
    return impact.compute(baseline=B, pilot=P, stops=stops(**kw))


def test_answer_sentence_comes_from_impact_1_only():
    r = result()
    # 12 x 60 = 720 min before, 12 x 40 = 480 min in the pilot, both over 30 days: 240 fewer, 33% less
    assert rv.answer_sentence(r, "Filler line 1") == (
        "Filler line 1 lost 240 fewer minutes in the pilot than in the 30 days before (33% less).")


def test_answer_sentence_when_downtime_went_up_and_when_too_few_stops():
    up = impact.compute(baseline=B, pilot=P, stops=stops(m_b=40.0, m_p=60.0))
    assert "more minutes in the pilot" in rv.answer_sentence(up, "Line 2") and "(50% more)" in rv.answer_sentence(up, "Line 2")
    few = impact.compute(baseline=B, pilot=P, stops=stops(n_p=3))
    assert rv.answer_sentence(few, "Line 2") == few.message and "Too few stops" in few.message


def test_daily_series_covers_every_day_of_both_windows_and_sums_to_the_totals():
    r = result(missing=True)
    days = rv.daily_series(r, stops(missing=True))
    assert len(days) == r.baseline.days + r.pilot.days
    assert sum(d.minutes for d in days if d.window == "baseline") == r.baseline.downtime_minutes
    assert sum(d.minutes for d in days if d.window == "pilot") == r.pilot.downtime_minutes
    assert sum(d.stops for d in days) == r.baseline.stops + r.pilot.stops   # the open stop is not counted
    assert days[0].day == B.start and days[-1].day == P.end and days[r.baseline.days].day == P.start


def test_stop_rows_are_the_counted_stops_newest_first_with_labels():
    r = result(missing=True)
    labels = {"p3": ("Capper", "Low air", "/work-orders/p3")}
    rows, cut = rv.stop_rows(r, stops(missing=True), labels)
    assert cut == 0 and len(rows) == r.baseline.stops + r.pilot.stops
    assert rows[0].started_at >= rows[-1].started_at and all(x.ref != "open" for x in rows)
    p3 = next(x for x in rows if x.ref == "p3")
    assert (p3.machine, p3.reason, p3.href, p3.minutes, p3.window) == ("Capper", "Low air", "/work-orders/p3", 40.0, "pilot")


def test_view_carries_the_fairness_checks_unfiltered():
    r = result(n_b=12, n_p=12, missing=True)
    v = rv.build_view(plan_id="p1", plant_name="Plant North", line_name="Filler line 1", sample=True, r=r, used=stops(missing=True))
    keys = [c.key for c in v.impact.checks]
    assert keys == ["min_sample", "equal_windows", "run_hours", "volume", "missing_end"]
    assert v.sample and v.pilot_start == P.start and v.stops_cut == 0
    assert not next(c for c in v.impact.checks if c.key == "missing_end").ok


def _pdf_text(data: bytes) -> str:
    pypdf = pytest.importorskip("pypdf")
    reader = pypdf.PdfReader(io.BytesIO(data))
    assert len(reader.pages) == 1
    return "\n".join(p.extract_text() for p in reader.pages)


def test_results_pdf_is_one_page_with_answer_fairness_and_sample_flag():
    from api.routes import plans as routes
    from api.routes.plans import PlanDetailOut

    r = result(missing=True)
    v = rv.build_view(plan_id="p1", plant_name="Plant North", line_name="Filler line 1", sample=True, r=r, used=stops(missing=True))
    plan = {"id": "00000000-0000-0000-0000-000000000001", "plant_id": "00000000-0000-0000-0000-000000000002", "line_id": None,
            "kind": "pilot", "status": "active", "start_date": "2026-11-02", "end_date": "2026-12-01",
            "fiscal_year_start_month": 1, "created_at": "2026-11-01T00:00:00Z"}
    fields = {k: f for k, f in PlanDetailOut.model_fields.items()}
    assert "plan" in fields
    d = _detail_stub(plan)
    text = _pdf_text(routes.render_results_pdf(d, view=v))
    assert "Filler line 1 lost" in text and "Is this fair?" in text and "Sample data" in text
    assert "Warning" in text and "no end time" in text and "Pass" in text
    assert "Success criteria agreed" in text and "Plant North" in text
    again = routes.render_results_pdf(d, view=v)
    assert again == routes.render_results_pdf(d, view=v)   # stable bytes


def _detail_stub(plan: dict):
    from api.routes.plans import PlanDetailOut, PlanOut

    try:
        po = PlanOut.model_validate(plan)
    except Exception:
        po = PlanOut.model_construct(**{**plan, "start_date": date(2026, 11, 2), "end_date": date(2026, 12, 1)})
    from api.routes.plans import PlanSummaryOut

    summary = PlanSummaryOut.model_construct(total=0, confirmed=0, met=0, all_met=False, headline="No criteria")
    return PlanDetailOut.model_construct(plan=po, plant_name="Plant North", line_name="Filler line 1", criteria=[], summary=summary,
                                         results_due=date(2026, 11, 26), referral=None)
