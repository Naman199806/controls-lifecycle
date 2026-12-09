"""Pricing, security and integrator pages (brief 115). Static checks, like test_landing.py.

Prices on the pages must match the one price book in packages/rules/src/rules/pricing.py (read as text, so this
suite needs nothing installed). Run: pytest apps/landing
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from test_landing import SITE, parse, visible_text

ROOT = SITE.parents[1]
PRICING_PY = ROOT / "packages" / "rules" / "src" / "rules" / "pricing.py"
NEW_PAGES = ["pricing.html", "security.html", "integrators.html"]


def book() -> dict[str, int]:
    src = PRICING_PY.read_text(encoding="utf-8")
    return {k: int(re.search(rf"^\s+{k}: int = (\d+)", src, re.M).group(1))
            for k in ("first_line", "extra_line", "plant_cap", "pilot_days")}


def usd(v: int) -> str:
    return f"${v:,}"


def html(name: str) -> str:
    return (SITE / name).read_text(encoding="utf-8")


def test_every_page_with_a_price_leads_with_the_free_pilot_and_the_cmms():
    b = book()
    lead = f"First line free for {b['pilot_days']} days"
    # index.html shows no Racklore price (its dollar figures are the hero's labelled demo data), but its
    # waitlist still leads with the free pilot
    assert lead in visible_text(parse("index.html"))
    for page in NEW_PAGES:
        text = visible_text(parse(page))
        prices = [text.index(usd(b[k])) for k in ("first_line", "extra_line", "plant_cap") if usd(b[k]) in text]
        if not prices:
            continue
        assert lead in text, page
        assert text.index(lead) < min(prices), page                 # the free pilot comes before any price
        assert "CMMS" in text, page


def test_pricing_page_numbers_come_from_the_price_book():
    b = book()
    page = html("pricing.html")
    for key in ("first_line", "extra_line"):  # brief 116: the plant cap is shown only after a pilot
        m = re.search(rf'data-price="{key}">\$([\d,]+)', page)
        assert m and m.group(1) == f"{b[key]:,}", key
    for n, cell in re.findall(r'data-example="(\d+)">\$([\d,]+)', page):
        n = int(n)
        listed = b["first_line"] + (n - 1) * b["extra_line"]
        expected = min(listed, b["plant_cap"]) if n > 3 else listed
        assert cell == f"{expected:,}", n
    assert usd(b["first_line"]) in visible_text(parse("integrators.html"))


def test_pricing_page_h1_is_the_free_pilot():
    h1 = re.sub(r"<[^>]+>", "", re.search(r"<h1[^>]*>(.*?)</h1>", html("pricing.html"), re.S).group(1))
    assert h1 == "First line free for 30 days."


@pytest.mark.parametrize("page", ["index.html", *NEW_PAGES])
def test_no_payment_fields_anywhere(page):
    c = parse(page)
    for tag in ("input", "select"):
        for attrs in c.find(tag):
            name = (attrs.get("name") or "") + (attrs.get("autocomplete") or "")
            assert not re.search(r"card|cc-|cvv|cvc|iban|expir|payment|billing", name, re.I), attrs
    assert "stripe" not in html(page).lower()


def test_security_page_says_read_only_and_answers_continuity():
    text = visible_text(parse("security.html")).lower()
    assert "read-only" in text and "cannot change anything in your plant" in text
    assert "no code in the product that writes to a plc" in text
    assert "what if racklore goes away" in text
    for must in ("at any time", "csv", "json", "documented", "escrow", "10 business days"):
        assert must in text, must
    assert "ai suggestion · needs review" in text
    assert not re.search(r"ai (decides|confirms|approves)", text)


def test_integrator_page_has_its_own_netlify_form_and_cobranded_report():
    c = parse("integrators.html")
    form = c.find("form", name="integrators")
    assert len(form) == 1 and form[0].get("data-netlify") == "true" and form[0].get("netlify-honeypot") == "bot-field"
    labels = {a.get("for") for a in c.find("label")}
    for name in ("name", "email", "company", "plants"):
        found = [a for t, a in c.tags if a.get("name") == name and t in ("input", "select")]
        assert len(found) == 1 and "required" in found[0] and found[0].get("id") in labels, name
    text = visible_text(c).lower()
    assert "co-branded" in text and "referral code" in text and "free for 30 days" in text


def test_index_links_the_new_pages_and_carries_the_referral_code():
    page = html("index.html")
    for target in NEW_PAGES:
        assert f'href="{target}"' in page, target
    index = parse("index.html")
    assert index.find("input", type="hidden", name="referral")
    js = html("main.js")
    assert 'input[name="referral"]' in js and "[A-Za-z0-9-]{3,40}" in js


@pytest.mark.parametrize("page", NEW_PAGES)
def test_new_pages_share_the_header_and_footer(page):
    c = parse(page)
    assert c.find("header", **{"class": "site-header is-solid"})
    assert c.find("footer", **{"class": "site-footer dark"})
    current = [a for t, a in c.tags if t == "a" and a.get("aria-current") == "page"]
    assert [a.get("href") for a in current] == [page]
