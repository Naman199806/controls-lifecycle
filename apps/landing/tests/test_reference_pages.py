"""Customers and About pages (brief 119). Static checks, like test_landing.py and test_commercial_pages.py.

No invented customers or testimonials: the Customers page lists stories only between the references markers, which
api.routes.references.write_customers_page fills from approved stories; checked in here it holds the honest empty
state. Run: pytest apps/landing
"""
from __future__ import annotations

import re

import pytest

from test_landing import HYPE, SITE, parse, visible_text

PAGES = ["customers.html", "about.html"]
START, END = "<!-- references:start -->", "<!-- references:end -->"


def html(name: str) -> str:
    return (SITE / name).read_text(encoding="utf-8")


@pytest.mark.parametrize("page", PAGES)
def test_structure_header_footer_and_current_page(page):
    c = parse(page)
    assert c.find("html")[0].get("lang") == "en" and c.find("meta", name="viewport")
    assert c.find("link", rel="stylesheet", href="styles.css") and len(c.find("h1")) == 1
    assert c.find("header", **{"class": "site-header is-solid"}) and c.find("footer", **{"class": "site-footer dark"})
    current = [a for t, a in c.tags if t == "a" and a.get("aria-current") == "page"]
    assert [a.get("href") for a in current] == [page, page]  # the row and the phone menu
    for other in PAGES:
        assert f'href="{other}"' in html(page)


@pytest.mark.parametrize("page", PAGES)
def test_no_scripts_trackers_or_other_hosts(page):
    c = parse(page)
    assert not c.find("script") and not c.find("iframe") and not c.find("img")
    for t, a in c.tags:
        for k in ("src", "href", "action"):
            v = a.get(k) or ""
            assert not v.startswith(("http:", "https:", "//")), (t, k, v)


@pytest.mark.parametrize("page", PAGES)
def test_copy_has_no_hype_or_exclamation(page):
    text = visible_text(parse(page)).lower()
    for word in HYPE:
        assert not re.search(rf"\b{re.escape(word)}\b", text), word
    assert "!" not in text


def test_customers_page_invents_no_customers_or_testimonials():
    page = html("customers.html")
    assert page.count(START) == 1 and page.count(END) == 1 and page.index(START) < page.index(END)
    inside = page[page.index(START) + len(START):page.index(END)]
    assert "data-ref-empty" in inside and "No published stories yet" in inside   # the honest empty state
    assert "data-story" not in page and "<blockquote" not in page                  # no story or quote checked in
    text = visible_text(parse("customers.html")).lower()
    for claim in ["trusted by", "% less", "% fewer", "saved $", "plants use", "logo"]:
        assert claim not in text, claim
    assert "approves it with their name" in text and "withdraw" in text and "confirmed" in text


def test_customers_page_has_a_reference_call_form_that_goes_to_the_founder():
    c = parse("customers.html")
    form = c.find("form", name="reference-call")
    assert form and form[0].get("data-netlify") == "true" and form[0].get("netlify-honeypot") == "bot-field"
    assert form[0].get("action") == "thanks.html"
    assert c.find("input", type="hidden", name="form-name", value="reference-call")
    for name in ("name", "email", "company", "role"):
        field = c.find("input", name=name)
        assert field and "required" in field[0], name
    text = visible_text(c).lower()
    assert "founder" in text and "not to the plant" in text
    assert not c.find("input", type="tel")                                       # nothing to reach a plant directly


def test_customers_page_renders_the_design_partner_program():
    text = visible_text(parse("customers.html"))
    assert "First line free for 30 days" in text and "discounted first year" in text
    assert "anonymised story that you approve" in text


def test_about_page_answers_who_where_and_continuity():
    text = visible_text(parse("about.html"))
    assert "founder" in text.lower() and "Read-only" in text
    for where in ("Render, US East (Virginia)", "Supabase Postgres", "Supabase Storage", "row-level security"):
        assert where in text, where
    for promise in ("Export at any time", "Documented formats", "Escrow on request", "10 business days"):
        assert promise in text, promise
    assert "<!-- FOUNDER-BACKGROUND" in html("about.html")                       # written by the founder, not invented


def test_about_continuity_matches_the_security_page():
    sec = visible_text(parse("security.html"))
    about = visible_text(parse("about.html"))
    for shared in ("CSV, Excel workbooks, JSON and PDF", "OpenAPI file", "third-party agent", "10 business days"):
        assert shared in sec and shared in about, shared


def test_about_where_data_lives_matches_the_security_overview():
    doc = (SITE.parents[1] / "docs" / "pilot" / "security-overview.md").read_text(encoding="utf-8")
    assert "Render (region `virginia`)" in doc and "Supabase Storage (private bucket" in doc
