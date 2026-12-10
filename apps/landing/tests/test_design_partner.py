"""Design-partner page (brief 135): what a design partner gets and gives, what they sign, and a request form.
Static checks, like test_landing.py. Run: pytest apps/landing"""
from __future__ import annotations

import re

from test_commercial_pages import book
from test_landing import HYPE, SITE, parse, visible_text

PAGE = "design-partner.html"


def test_page_basics_header_and_footer():
    c = parse(PAGE)
    assert c.find("html", lang="en") and c.find("meta", name="viewport")
    assert c.find("header", **{"class": "site-header is-solid"}) and c.find("footer", **{"class": "site-footer dark"})
    current = [a for t, a in c.tags if t == "a" and a.get("aria-current") == "page"]
    assert [a.get("href") for a in current] == [PAGE]
    assert len(c.find("h1")) == 1


def test_says_what_a_partner_gets_and_gives_and_signs():
    text = visible_text(parse(PAGE))
    assert f"First line free for {book()['pilot_days']} days" in text
    for must in ("What a design partner gets", "What a design partner gives", "What you sign",
                 "never writes to a PLC, MES or CMMS", "security pack", "weekly check-in", "delete our copy",
                 "time to fix a stop", "repeat stops", "discontinued parts", "OEE", "non-binding letter of intent",
                 "It is not a contract", "Review it with your counsel", "no obligation to buy", "CMMS"):
        assert must.lower() in text.lower(), must


def test_request_form_is_a_netlify_form_with_honeypot_and_labelled_required_fields():
    c = parse(PAGE)
    form = c.find("form", name="design-partner")
    assert len(form) == 1 and form[0].get("data-netlify") == "true" and form[0].get("netlify-honeypot") == "bot-field"
    assert form[0].get("action") == "thanks.html" and form[0].get("method") == "POST"
    assert c.find("input", type="hidden", name="form-name", value="design-partner")
    labels = {a.get("for") for a in c.find("label")}
    for name in ("name", "email", "company", "role", "line"):
        found = [a for t, a in c.tags if a.get("name") == name and t in ("input", "select")]
        assert len(found) == 1 and "required" in found[0] and found[0].get("id") in labels, name


def test_no_payment_fields_no_scripts_no_hype():
    page = (SITE / PAGE).read_text(encoding="utf-8")
    c = parse(PAGE)
    for tag in ("input", "select"):
        for attrs in c.find(tag):
            name = (attrs.get("name") or "") + (attrs.get("autocomplete") or "")
            assert not re.search(r"card|cc-|cvv|cvc|iban|expir|payment|billing", name, re.I), attrs
    assert "<script" not in page.lower() and "http://" not in page and "https://" not in page
    text = visible_text(c).lower()
    for word in HYPE:
        assert not re.search(rf"\b{re.escape(word)}\b", text), word
    assert "!" not in text


def test_no_price_before_the_free_pilot():
    text = visible_text(parse(PAGE))
    assert "$" not in text.split("First line free for 30 days", 1)[0]
