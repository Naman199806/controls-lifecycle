"""Static checks for the free part lookup page (brief 80): apps/landing/lookup/.

Plain HTML + one same-origin script, no build step, so these tests read the files.
Run: pytest apps/landing
"""
from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

PAGE_DIR = Path(__file__).resolve().parents[1]
HTML = (PAGE_DIR / "index.html").read_text(encoding="utf-8")
JS = (PAGE_DIR / "lookup.js").read_text(encoding="utf-8")
CSS = (PAGE_DIR / "lookup.css").read_text(encoding="utf-8")
API_PATH = "/public/parts/lookup"


class Tags(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.text: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        if tag in ("script", "style"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.text.append(data)

    def find(self, tag: str, **attrs: str) -> list[dict[str, str | None]]:
        return [a for t, a in self.tags if t == tag and all(a.get(k) == v for k, v in attrs.items())]


@pytest.fixture(scope="module")
def page() -> Tags:
    t = Tags()
    t.feed(HTML)
    return t


def visible(page: Tags) -> str:
    return " ".join(" ".join(page.text).split())


def test_head_basics(page):
    assert re.search(r'<html lang="en">', HTML)
    assert page.find("meta", name="viewport")
    assert "Part lifecycle lookup" in HTML.split("<title>")[1].split("</title>")[0]
    desc = page.find("meta", name="description")
    assert desc and "catalog number" in desc[0]["content"]
    assert page.find("link", rel="canonical")


def test_only_own_assets_no_third_party(page):
    scripts = [a.get("src") for a in page.find("script")]
    assert scripts == ["lookup.js"]
    styles = [a["href"] for a in page.find("link", rel="stylesheet")]
    assert styles == ["../styles.css", "lookup.css"]
    for t, a in page.tags:
        for k in ("src", "href"):
            v = a.get(k) or ""
            assert not v.startswith(("http://", "//")), v
            if v.startswith("https://"):
                assert t == "link" and a.get("rel") == "canonical", v
    assert "url(http" not in CSS


def test_api_base_is_configured_in_a_meta_tag(page):
    meta = page.find("meta", name="racklore-api")
    assert meta and meta[0]["content"].startswith("https://")
    assert 'meta[name="racklore-api"]' in JS and API_PATH in JS


def test_search_form_works_without_script_as_a_get_with_limits(page):
    form = page.find("form", id="lookup-form")[0]
    assert form["method"].lower() == "get" and form["role"] == "search"
    q = page.find("input", name="q")[0]
    assert q["id"] == "q" and q["maxlength"] == "40" and "required" in q
    assert q["pattern"] == "[A-Za-z0-9 ./_+\\-]+"
    assert page.find("label", **{"for": "q"})


def test_notify_form_posts_to_the_existing_waitlist_form(page):
    form = page.find("form", id="notify-form")[0]
    assert form["method"].upper() == "POST" and form["action"] == "/thanks.html"
    assert "data-netlify" not in form  # the waitlist form is defined once, on the home page
    assert page.find("input", type="hidden", name="form-name", value="waitlist")
    assert page.find("input", name="bot-field")
    email = page.find("input", name="email")[0]
    assert email["type"] == "email" and "required" in email and page.find("label", **{"for": email["id"]})
    for hidden in ("name", "company", "role", "plants"):  # the waitlist form's other fields
        assert page.find("input", type="hidden", name=hidden), hidden


def test_sign_up_link(page):
    assert page.find("a", href="/#waitlist")


def test_result_region_is_announced(page):
    region = page.find("div", id="results")[0]
    assert region["aria-live"] == "polite"


def test_script_builds_dom_safely_and_encodes_the_query():
    assert "innerHTML" not in JS and "insertAdjacentHTML" not in JS and "eval(" not in JS
    assert "encodeURIComponent" in JS
    assert "textContent" in JS


def test_script_talks_only_to_the_configured_api():
    assert JS.count("fetch(") == 1
    assert "credentials: \"omit\"" in JS


def test_trust_labels_and_no_safety_claims(page):
    text = visible(page) + " " + JS
    assert "Rule verdict" in JS
    assert "AI" not in re.findall(r"\bAI\b", JS)
    for banned in ("safe to install", "guaranteed", "drop-in replacement for sure"):
        assert banned not in text.lower()
    assert "!" not in visible(page)


def test_every_status_has_a_label_and_style():
    for status in ("active", "active_mature", "end_of_life", "discontinued", "unknown"):
        assert status in JS
        assert f"st-{status}" in CSS


def test_states_are_handled_in_script():
    for state in ("loading", "not-found", "rate-limited", "error"):
        assert state in JS, state
    assert "Retry-After" in JS and "request_id" in JS
