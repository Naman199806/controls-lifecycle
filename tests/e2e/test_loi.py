"""E2E (brief 135): a good call -> a clean, non-binding LOI -> the plant reads and downloads it -> signed -> the deck
count.

The founder (platform admin) prepares a draft with the published price from rules.pricing and two success criteria
-> downloads the one-page PDF -> marks it sent, which makes the plant's signed link and the email text (nothing is
sent by Racklore) -> the plant opens the link without logging in and downloads the PDF and Word file -> 8 days later
the founder's view reminds them to follow up -> the plant signs, the founder records the signed file -> the deck
line says "1 signed LOI" and the old link still shows the letter as signed. A plant user can never reach the admin
routes. The landing page offers the design-partner request form. In-memory store fake (services/api/tests), no
network, no AI.
"""
from __future__ import annotations

import re
import sys
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
try:
    import reports  # noqa: F401
except ImportError:  # until tests/e2e/requirements.txt installs packages/reports (PR integration notes)
    sys.path.insert(0, str(ROOT / "packages" / "reports" / "src"))

NOW = datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc)


@pytest.fixture
def env(monkeypatch):
    from api.routes import loi as routes
    from loi_fake import FakeLois
    from v3_harness import make_client, principal

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("LOI_FOUNDER_NAME", "Sam Founder")
    fake = FakeLois(NOW)
    monkeypatch.setattr(routes, "_repo", lambda: fake)
    monkeypatch.setattr(routes, "admin_session", fake.session)
    clock = {"now": NOW}
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_loi_now] = lambda: clock["now"]
    who.current = principal(scopes=frozenset({"admin"}))
    return c, who, clock, principal


def test_good_call_to_signed_loi_to_deck_count(env):
    from rules.pricing import PRICE_BOOK

    c, who, clock, principal = env
    opts = c.get("/admin/lois/options").json()
    assert opts["published_price"] == PRICE_BOOK.first_line

    # 1. the founder prepares the draft right after the call
    draft = c.post("/admin/lois", json={
        "plant_name": "Synthetic Foods Plant 3", "contact_name": "Jordan Lee", "contact_title": "Plant manager",
        "contact_email": "jordan@example.test", "line_name": "Bottling line 2", "pilot_start": "2027-01-11",
        "success_criteria": [{"key": "time_to_fix", "target": 20}, {"key": "repeat_stops", "target": 15}],
    }).json()
    assert draft["status"] == "draft" and draft["price_after_pilot"] == PRICE_BOOK.first_line
    pdf = c.get(f"/admin/lois/{draft['id']}/pdf").content
    assert pdf.startswith(b"%PDF-") and len(re.findall(rb"/Type\s*/Page(?!s)", pdf)) == 1

    # 2. mark sent: link + prepared email; Racklore sends nothing
    sent = c.post(f"/admin/lois/{draft['id']}/send").json()
    assert sent["sent_by_racklore"] is False
    link = sent["loi"]["link"]
    assert link in sent["email"]["body"] and sent["email"]["attachment"] == "LOI-Synthetic-Foods-Plant-3.pdf"

    # 3. the plant opens the link (no login) and downloads both files
    who.current = principal(scopes=frozenset({"plant:read"}))
    page = c.get(link)
    assert page.status_code == 200 and "Bottling line 2" in page.text
    assert "Non-binding letter of intent. Not a contract. Review with your counsel." in page.text
    assert c.get(f"{link}/pdf").content.startswith(b"%PDF-")
    assert c.get(f"{link}/docx").content[:2] == b"PK"
    assert c.get("/admin/lois").status_code == 403                       # a plant user never sees the founder view

    # 4. eight days later the founder's view says follow up
    who.current = principal(scopes=frozenset({"admin"}))
    clock["now"] = NOW + timedelta(days=8)
    s = c.get("/admin/lois/summary").json()
    assert [r["id"] for r in s["reminders"]] == [draft["id"]] and s["reminders"][0]["days_since_sent"] == 8
    assert s["deck_line"] == "No signed LOIs yet"

    # 5. signed: the deck count moves and the plant's link shows it as signed
    signed = c.post(f"/admin/lois/{draft['id']}/signed",
                    json={"signed_file_ref": "drive:LOIs/Synthetic-Foods-signed.pdf", "signed_on": "2026-12-16"}).json()
    assert signed["status"] == "signed" and signed["needs_reminder"] is False
    s = c.get("/admin/lois/summary").json()
    assert s["deck_line"] == "1 signed LOI" and s["counts"]["signed"] == 1 and s["reminders"] == []
    assert "Signed on 2026-12-16" in c.get(link).text


class _Forms(HTMLParser):
    def __init__(self):
        super().__init__()
        self.forms: list[dict] = []
        self.fields: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self.forms.append(a)
        if tag in ("input", "select", "textarea") and a.get("name"):
            self.fields.append(a["name"])


def test_landing_offers_the_design_partner_request_form():
    p = _Forms()
    p.feed((ROOT / "apps" / "landing" / "design-partner.html").read_text(encoding="utf-8"))
    assert [f.get("name") for f in p.forms] == ["design-partner"]
    assert {"name", "email", "company", "line", "role"} <= set(p.fields)
