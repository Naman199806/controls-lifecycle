"""Design-partner LOI store helpers that need no database (brief 135)."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from store import loi
from store.errors import StoreInvalidInput

NOW = datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc)


def good(**kw) -> loi.LoiIn:
    base = dict(plant_name="Synthetic Plant", contact_name="Jordan Lee", contact_email=" Jordan@Example.TEST ",
                line_name="Line 2", pilot_start=date(2027, 1, 11), price_after_pilot=6000,
                success_criteria=(loi.LoiCriterionIn("time_to_fix", 20),))
    base.update(kw)
    return loi.LoiIn(**base)


def test_clean_trims_and_lowercases_email():
    c = loi.clean(good(contact_title="  "))
    assert c.contact_email == "jordan@example.test" and c.contact_title is None


@pytest.mark.parametrize("kw", [
    {"plant_name": " "}, {"contact_name": "x" * 201}, {"contact_email": "not-an-email"}, {"line_name": ""},
    {"price_after_pilot": -1}, {"pilot_days": 0}, {"pilot_days": 91}, {"notes": "n" * 4001},
    {"success_criteria": (loi.LoiCriterionIn("magic", 1),)},
    {"success_criteria": (loi.LoiCriterionIn("time_to_fix", 0),)},
    {"success_criteria": (loi.LoiCriterionIn("oee_change", 101),)},
    {"success_criteria": (loi.LoiCriterionIn("repeat_stops", 5), loi.LoiCriterionIn("repeat_stops", 6))},
])
def test_clean_rejects_bad_values_before_sql(kw):
    with pytest.raises(StoreInvalidInput):
        loi.clean(good(**kw))


def test_criteria_keys_match_the_brief():
    assert loi.CRITERIA_KEYS == ("time_to_fix", "repeat_stops", "discontinued_parts", "oee_change")


def _row(status="sent", sent=NOW - timedelta(days=8)) -> loi.Loi:
    return loi.Loi(id=loi.uuid7(), plant_name="P", contact_name="C", contact_title=None, contact_email="c@x.test",
                   line_name="L", pilot_start=date(2027, 1, 1), pilot_days=30, success_criteria=(),
                   price_after_pilot=6000, currency="USD", status=status, sent_at=sent, signed_on=None,
                   decided_at=None, signed_file_ref=None, notes=None, link_nonce=None, link_expires_at=None,
                   created_by=None, created_at=NOW, updated_at=NOW)


def test_days_since_sent_and_reminder_after_seven_days_in_sent():
    assert loi.days_since_sent(_row(sent=NOW - timedelta(days=8, hours=1)), NOW) == 8
    assert loi.needs_reminder(_row(sent=NOW - timedelta(days=7)), NOW)
    assert not loi.needs_reminder(_row(sent=NOW - timedelta(days=6, hours=23)), NOW)
    assert not loi.needs_reminder(_row(status="signed"), NOW)
    assert loi.days_since_sent(_row(status="draft", sent=None), NOW) is None


def test_deck_line():
    assert loi.deck_line(0) == "No signed LOIs yet"
    assert loi.deck_line(1) == "1 signed LOI"
    assert loi.deck_line(3) == "3 signed LOIs"
