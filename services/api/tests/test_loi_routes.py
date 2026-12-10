"""Design-partner LOI routes (brief 135): admin only, plus the plant's signed link page. In-memory store fake."""
from __future__ import annotations

import io
import sys
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

try:
    import reports  # noqa: F401
except ImportError:  # until CI installs packages/reports (PR integration notes)
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "packages" / "reports" / "src"))

from api.routes import loi as routes
from loi_fake import FakeLois
from v3_harness import make_client, principal

NOW = datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc)
ADMIN = principal(scopes=frozenset({"admin"}))
PLANT_USER = principal(scopes=frozenset({"plant:read", "plant:write", "review:write", "ai:use"}))

BODY = {"plant_name": "Synthetic Foods Plant 3", "contact_name": "Jordan Lee", "contact_title": "Plant manager",
        "contact_email": "jordan@example.test", "line_name": "Bottling line 2", "pilot_start": "2027-01-11",
        "success_criteria": [{"key": "time_to_fix", "target": 20}, {"key": "discontinued_parts", "target": 5}],
        "notes": "Met at the plant tour"}


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.delenv("LOI_LINK_SECRET", raising=False)
    monkeypatch.setenv("LOI_FOUNDER_NAME", "Sam Founder")
    fake = FakeLois(NOW)
    monkeypatch.setattr(routes, "_repo", lambda: fake)
    monkeypatch.setattr(routes, "admin_session", fake.session)
    clock = {"now": NOW}
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_loi_now] = lambda: clock["now"]
    who.current = ADMIN
    return c, who, fake, clock


def make(c, **kw) -> dict:
    r = c.post("/admin/lois", json={**BODY, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def test_only_platform_admins(env):
    c, who, _, _ = env
    who.current = PLANT_USER
    for method, path in (("get", "/admin/lois"), ("get", "/admin/lois/summary"), ("post", "/admin/lois"),
                         ("get", "/admin/lois/options")):
        r = getattr(c, method)(path, **({"json": BODY} if method == "post" else {}))
        assert r.status_code == 403, path


def test_options_list_the_criteria_and_the_published_price(env):
    c, *_ = env
    o = c.get("/admin/lois/options").json()
    assert [x["key"] for x in o["criteria"]] == ["time_to_fix", "repeat_stops", "discontinued_parts", "oee_change"]
    from rules.pricing import PRICE_BOOK
    assert o["published_price"] == PRICE_BOOK.first_line and o["pilot_days"] == PRICE_BOOK.pilot_days
    assert o["remind_after_days"] == 7 and o["footer"].startswith("Non-binding letter of intent.")


def test_create_defaults_to_the_published_price_and_edits_drafts(env):
    c, *_ = env
    from rules.pricing import PRICE_BOOK
    a = make(c)
    assert a["status"] == "draft" and a["price_after_pilot"] == PRICE_BOOK.first_line and a["link"] is None
    assert a["days_since_sent"] is None and a["needs_reminder"] is False
    r = c.put(f"/admin/lois/{a['id']}", json={**BODY, "line_name": "Bottling line 3", "price_after_pilot": 5000})
    assert r.status_code == 200 and r.json()["line_name"] == "Bottling line 3" and r.json()["price_after_pilot"] == 5000
    assert c.get(f"/admin/lois/{a['id']}").json()["line_name"] == "Bottling line 3"


def test_bad_input_is_a_clean_422(env):
    c, *_ = env
    assert c.post("/admin/lois", json={**BODY, "success_criteria": [{"key": "magic", "target": 3}]}).status_code == 422
    assert c.post("/admin/lois", json={**BODY, "contact_email": "nope"}).status_code == 422
    assert c.post("/admin/lois", json={**BODY, "extra": 1}).status_code == 422


def test_send_prepares_the_email_and_link_but_sends_nothing(env):
    c, _, fake, _ = env
    a = make(c)
    r = c.post(f"/admin/lois/{a['id']}/send")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["loi"]["status"] == "sent" and out["loi"]["days_since_sent"] == 0
    link = out["loi"]["link"]
    assert link.startswith("/public/loi/")
    e = out["email"]
    assert e["to"] == "jordan@example.test" and "Synthetic Foods Plant 3" in e["subject"]
    assert link in e["body"] and e["body"].rstrip().endswith("Sam Founder")
    assert out["sent_by_racklore"] is False
    assert c.get(f"/admin/lois/{a['id']}/email").json()["body"] == e["body"]
    assert c.put(f"/admin/lois/{a['id']}", json=BODY).status_code == 409          # sent: content is frozen
    assert c.put(f"/admin/lois/{a['id']}/notes", json={"notes": "Chased"}).json()["notes"] == "Chased"


def test_email_needs_a_link(env):
    c, *_ = env
    a = make(c)
    assert c.get(f"/admin/lois/{a['id']}/email").status_code == 409


def test_founder_downloads_pdf_and_docx(env):
    c, *_ = env
    a = make(c)
    pdf = c.get(f"/admin/lois/{a['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF-")
    assert pdf.headers["content-type"] == "application/pdf"
    assert 'filename="LOI-Synthetic-Foods-Plant-3.pdf"' in pdf.headers["content-disposition"]
    docx = c.get(f"/admin/lois/{a['id']}/docx")
    assert docx.status_code == 200 and "word/document.xml" in zipfile.ZipFile(io.BytesIO(docx.content)).namelist()


def test_summary_reminder_after_seven_days_and_deck_count(env):
    c, _, _, clock = env
    a, b, d = make(c), make(c, plant_name="Plant B"), make(c, plant_name="Plant D")
    clock["now"] = NOW - timedelta(days=8)
    c.post(f"/admin/lois/{a['id']}/send")
    c.post(f"/admin/lois/{d['id']}/send")
    clock["now"] = NOW
    c.post(f"/admin/lois/{b['id']}/send")
    r = c.post(f"/admin/lois/{d['id']}/signed", json={"signed_file_ref": "drive:LOI-D-signed.pdf",
                                                      "signed_on": "2026-12-08"})
    assert r.status_code == 200 and r.json()["status"] == "signed"
    s = c.get("/admin/lois/summary").json()
    assert s["counts"] == {"draft": 0, "sent": 2, "signed": 1, "declined": 0, "expired": 0}
    assert s["deck_line"] == "1 signed LOI" and s["signed"] == 1
    assert [x["id"] for x in s["reminders"]] == [a["id"]]
    assert s["reminders"][0]["days_since_sent"] == 8 and s["reminders"][0]["needs_reminder"] is True
    listed = c.get("/admin/lois", params={"status": "sent"}).json()["items"]
    assert {x["id"] for x in listed} == {a["id"], b["id"]}


def test_declined_expired_and_bad_transitions(env):
    c, *_ = env
    a = make(c)
    assert c.post(f"/admin/lois/{a['id']}/signed", json={"signed_file_ref": "x", "signed_on": "2026-12-09"}
                  ).status_code == 409
    assert c.post(f"/admin/lois/{a['id']}/expired").status_code == 409
    assert c.post(f"/admin/lois/{a['id']}/declined").json()["status"] == "declined"
    assert c.get(f"/admin/lois/{a['id']}x").status_code == 422
    import uuid
    assert c.get(f"/admin/lois/{uuid.uuid4()}").status_code == 404


# ---- the plant's signed link ----------------------------------------------------------------------------------

def sent_link(c) -> tuple[dict, str]:
    a = make(c, plant_name="A&B <Plant>")
    out = c.post(f"/admin/lois/{a['id']}/send").json()
    return out["loi"], out["loi"]["link"]


def test_link_page_shows_the_letter_and_download_links_without_login(env):
    c, who, _, _ = env
    loi, link = sent_link(c)
    who.current = PLANT_USER                         # the public page does not use the principal at all
    r = c.get(link)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    page = r.text
    assert "A&amp;B &lt;Plant&gt;" in page and "<Plant>" not in page       # escaped
    assert "free 30-day pilot" in page and "Time to fix a stop falls by at least 20%" in page
    assert "Non-binding letter of intent. Not a contract. Review with your counsel." in page
    assert f'href="{link}/pdf"' in page and f'href="{link}/docx"' in page
    assert "<script" not in page.lower()
    assert "default-src 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-robots-tag"] == "noindex" and r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["cache-control"] == "no-store"
    pdf = c.get(f"{link}/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF-")
    assert c.get(f"{link}/docx").status_code == 200


def test_link_fails_when_tampered_replaced_stopped_or_expired(env):
    c, _, _, clock = env
    loi, link = sent_link(c)
    token = link.rsplit("/", 1)[1]
    rid, exp, sig = token.split(".")
    bad = f"/public/loi/{rid}.{exp}.{'0' * 64}"
    assert c.get(bad).status_code == 403
    assert c.get("/public/loi/not-a-token").status_code == 422      # fails the token pattern
    new = c.post(f"/admin/lois/{loi['id']}/link").json()["link"]
    assert new != link and c.get(link).status_code == 403 and c.get(new).status_code == 200
    clock["now"] = NOW + timedelta(days=61)
    assert c.get(new).status_code == 410
    clock["now"] = NOW
    assert c.delete(f"/admin/lois/{loi['id']}/link").json()["link"] is None
    assert c.get(new).status_code == 403


def test_link_stops_once_declined(env):
    c, *_ = env
    loi, link = sent_link(c)
    c.post(f"/admin/lois/{loi['id']}/declined")
    assert c.get(link).status_code == 410


def test_link_secret_required_outside_dev(monkeypatch):
    monkeypatch.delenv("LOI_LINK_SECRET", raising=False)
    assert routes.link_secret({"APP_ENV": "prod"}) is None
    assert routes.link_secret({"APP_ENV": "prod", "LOI_LINK_SECRET": "s3"}) == "s3"
    assert routes.link_secret({"APP_ENV": "test"}) == routes.DEV_LINK_SECRET
