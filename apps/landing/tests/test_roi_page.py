"""Brief 134: the downtime cost and ROI calculator page. Static checks, like test_landing.py.

roi.js mirrors packages/rules/src/rules/roi.py: the golden vectors in fixtures/roi_vectors.json come from that
module (packages/rules/tests/test_roi.py keeps them current) and are replayed here through node when it is
installed. Prices are checked against the price book as text, so this suite needs nothing installed.
Run: pytest apps/landing
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

from test_landing import HYPE, SITE, parse, visible_text

ROOT = SITE.parents[1]
PAGE = "roi.html"
HTML = (SITE / PAGE).read_text(encoding="utf-8")
JS = (SITE / "roi.js").read_text(encoding="utf-8")
CSS = (SITE / "roi.css").read_text(encoding="utf-8")
VECTORS = SITE / "tests" / "fixtures" / "roi_vectors.json"
PRICING_PY = ROOT / "packages" / "rules" / "src" / "rules" / "pricing.py"
ROI_PY = ROOT / "packages" / "rules" / "src" / "rules" / "roi.py"
COST_URLS = [
    "https://assets.new.siemens.com/siemens/assets/api/uuid:1b43afb5-2d07-47f7-9eb7-893fe7d0bc59/TCOD-2024_original.pdf",
    "https://blog.siemens.com/2024/07/the-true-cost-of-an-hours-downtime-an-industry-analysis/",
    "https://new.abb.com/news/detail/129763",
]


def test_page_basics_header_footer_and_one_h1():
    c = parse(PAGE)
    assert c.find("html")[0].get("lang") == "en" and c.find("meta", name="viewport")
    assert c.find("link", rel="stylesheet", href="styles.css") and c.find("link", rel="stylesheet", href="roi.css")
    assert len(c.find("h1")) == 1
    assert c.find("header", **{"class": "site-header is-solid"})
    assert c.find("footer", **{"class": "site-footer dark"})


def test_only_its_own_script_and_nothing_from_other_hosts():
    c = parse(PAGE)
    assert c.find("script") == [{"src": "roi.js", "defer": None}]
    for tag, attrs in c.tags:
        assert "style" not in attrs, (tag, "inline style is blocked by the CSP")
        for key in ("src", "href", "srcset"):
            value = attrs.get(key) or ""
            if tag == "a" and key == "href":
                continue
            assert not re.search(r"(https?:)?//", value), (tag, value)
    assert "@import" not in CSS


def test_no_network_cookies_or_storage_in_the_script():
    for api in ["fetch(", "XMLHttpRequest", "sendBeacon", "WebSocket", "EventSource", "import(", "localStorage",
                "sessionStorage", "document.cookie", "innerHTML", "insertAdjacentHTML"]:
        assert api not in JS, api


def test_every_input_is_labelled():
    c = parse(PAGE)
    labels = {a.get("for") for t, a in c.tags if t == "label"}
    for t, a in c.tags:
        if t in ("input", "select"):
            assert a.get("id") in labels, a.get("id")
    for field in ["industry", "cost_per_hour", "stops_per_month", "minutes_to_fix", "repeat_share_pct", "lines",
                  "fix_time_reduction_pct", "repeat_reduction_pct"]:
        assert field in labels, field


def test_racklore_effects_are_labelled_assumptions_with_conservative_defaults():
    text = visible_text(parse(PAGE))
    assert "assumption, adjust to your plant" in text
    assert "not measured results" in text
    assert re.search(r'id="fix_time_reduction_pct"[^>]*value="20"', HTML)
    assert re.search(r'id="repeat_reduction_pct"[^>]*value="25"', HTML)


def test_outputs_and_pdf_button_are_there():
    ids = {a.get("id") for _, a in parse(PAGE).tags if a.get("id")}
    for out in ["out-cost", "out-saving", "out-sensitivity", "out-formulas", "roi-pdf"]:
        assert out in ids, out
    # Prices are quoted after a pilot, never shown on the public site (Dec 9): no price or payback output.
    assert "out-price" not in ids and "out-payback" not in ids
    assert 'set("out-price"' not in JS and 'set("out-payback"' not in JS
    assert "Download as PDF" in visible_text(parse(PAGE))
    assert "@media print" in CSS


def test_links_every_cited_cost_source():
    hrefs = {a.get("href") for t, a in parse(PAGE).tags if t == "a"}
    for url in COST_URLS:
        assert url in hrefs, url
        assert url in JS, url
        assert url in ROI_PY.read_text(encoding="utf-8"), url


def test_figures_are_quoted_not_rounded_up_and_tied_to_their_industry():
    text = visible_text(parse(PAGE))
    assert "Automotive: $2.3 million per hour" in text
    assert "FMCG/CPG: about $36,000 per hour" in text
    assert "$10,000 to $500,000 per hour" in text
    assert "11% of revenue (8% in 2019)" in text
    # the automotive figure is never the default
    assert re.search(r'<option value="industrial" selected>', HTML)


def test_no_guarantees_or_unsourced_up_to_claims():
    text = visible_text(parse(PAGE)).lower()
    assert "not a guarantee" in text
    assert "guaranteed" not in text and "we guarantee" not in text
    assert "up to" not in text
    for word in HYPE:
        assert not re.search(rf"\b{re.escape(word)}\b", text), word
    assert "!" not in text


def test_no_cookies_said_and_nothing_is_sent():
    text = visible_text(parse(PAGE))
    assert "Nothing you type is sent or stored" in text and "no cookies" in text


def test_price_book_mirror_matches_pricing_py():
    src = PRICING_PY.read_text(encoding="utf-8")
    book = {k: int(re.search(rf"^\s+{k}: int = (\d+)", src, re.M).group(1))
            for k in ("first_line", "extra_line", "pilot_days")}
    js_book = re.search(r"var BOOK = \{([^}]*)\}", JS).group(1)
    for k, v in book.items():
        assert re.search(rf"\b{k}: {v}\b", js_book), (k, v)
    assert f"first line free for {book['pilot_days']} days" in visible_text(parse(PAGE)).lower()



@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_roi_js_reproduces_the_golden_vectors():
    script = ("const R=require(process.argv[1]);const v=require(process.argv[2]);"
              "process.stdout.write(JSON.stringify(v.map(c=>{const r=R.calculate(c.inputs);return {"
              "cost_per_hour:r.cost_per_hour,downtime_hours_today:r.downtime_hours_today,"
              "downtime_cost_today:r.downtime_cost_today,downtime_hours_after:r.downtime_hours_after,"
              "saving_per_year:r.saving_per_year,price_per_year:r.price_per_year,payback_weeks:r.payback_weeks,"
              "half_saving_per_year:r.half_saving_per_year,half_payback_weeks:r.half_payback_weeks,"
              "sensitivity_text:r.sensitivity_text,payback_text:r.payback_text};})))")
    out = subprocess.run(["node", "-e", script, str(SITE / "roi.js"), str(VECTORS)], capture_output=True,
                         text=True, check=True, timeout=60).stdout
    got = json.loads(out)
    vectors = json.loads(VECTORS.read_text(encoding="utf-8"))
    assert len(got) == len(vectors) >= 6
    for g, v in zip(got, vectors):
        assert g == v["expected"], v["inputs"]
