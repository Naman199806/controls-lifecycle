"""Brief 388: "your own stop log, no sign-up" (try.html). Static checks, plus the page's numbers against the app's own
/try rules (apps/web/features/try/stop-log.ts) through node. The browser checks are in test_try_browser.py.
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
APP_RULES = ROOT / "apps" / "web" / "features" / "try" / "stop-log.ts"
APP_FIXTURE = APP_RULES.parent / "fixtures" / "line-4-stops.csv"
LOGS = SITE / "tests" / "fixtures" / "try_logs"
HTML = (SITE / "try.html").read_text(encoding="utf-8")
JS = (SITE / "try.js").read_text(encoding="utf-8")
CORE = (SITE / "try-core.js").read_text(encoding="utf-8")
CSS = (SITE / "try.css").read_text(encoding="utf-8")

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def node(script: str, *args: str) -> object:
    out = subprocess.run(["node", "-e", script, *args], capture_output=True, text=True, check=True, timeout=120,
                         encoding="utf-8").stdout
    return json.loads(out)


def page_result(log, mapping: dict | None = None) -> dict:
    """What try.js shows for a file: read, columns placed, date order detected, then summarised."""
    script = ("const T=require(process.argv[1]);const fs=require('fs');"
              "const rows=T.core.parseDelimited(fs.readFileSync(process.argv[2],'utf8'));"
              "const h=T.core.findHeader(rows);const m=JSON.parse(process.argv[3])||T.core.autoMap(rows[h]);"
              "const d=T.detectOrder(rows,h,m);"
              "process.stdout.write(JSON.stringify({order:d,...T.summarize(rows,h,m,d.order)}));")
    return node(script, str(SITE / "try.js"), str(log), json.dumps(mapping))


# --- the page --------------------------------------------------------------------------------

def test_page_basics_and_the_two_scripts():
    c = parse("try.html")
    assert c.find("html")[0].get("lang") == "en" and c.find("meta", name="viewport")
    assert len(c.find("h1")) == 1
    assert c.find("script") == [{"src": "try-core.js", "defer": None}, {"src": "try.js", "defer": None}]
    assert c.find("input", type="file")
    for tag, attrs in c.tags:
        assert "style" not in attrs, (tag, "inline style is blocked by the CSP")
        for key in ("src", "href", "srcset", "action"):
            if not (tag == "a" and key == "href"):
                assert not re.search(r"(https?:)?//", attrs.get(key) or ""), (tag, key)
    assert not c.find("form"), "the file's content has no form to go into"
    assert "@import" not in CSS and "//" not in "".join(re.findall(r"url\(([^)]+)\)", CSS))


def test_every_font_is_fetched_with_the_page():
    """A font first needed by the result would be a request after the page was loaded."""
    preloaded = {a["href"] for a in parse("try.html").find("link", rel="preload")}
    assert preloaded == {f"fonts/{p.name}" for p in (SITE / "fonts").glob("*.woff2")}


def test_header_and_footer_are_the_sites():
    other = (SITE / "thanks.html").read_text(encoding="utf-8")
    for tag in ("header", "footer"):
        part = lambda h: re.search(rf"<{tag} .*?</{tag}>", h, re.S).group(0)
        assert part(HTML) == part(other), tag


def test_the_page_says_what_it_does_with_the_file():
    text = visible_text(parse("try.html"))
    assert "Nothing leaves your browser" in text and "makes no request" in text
    assert "made-up" in text
    assert "Calculated in your browser" in HTML + JS
    for word in HYPE:
        assert not re.search(rf"\b{re.escape(word)}\b", text.lower()), word
    assert "!" not in text
    assert any(a.get("href") == "pricing.html" for a in parse("try.html").find("a"))


@pytest.mark.parametrize("source", [JS, CORE], ids=["try.js", "try-core.js"])
def test_scripts_cannot_send_or_keep_anything(source):
    for api in ["fetch(", "XMLHttpRequest", "sendBeacon", "WebSocket", "EventSource", "import(", "localStorage",
                "sessionStorage", "indexedDB", "document.cookie", "innerHTML", "insertAdjacentHTML", "new Image"]:
        assert api not in source, api


def test_no_gradients_and_a_print_layout():
    assert "gradient(" not in CSS and "box-shadow" not in CSS
    assert "@media print" in CSS


def test_the_hero_and_the_roi_page_link_here():
    hero = (SITE / "index.html").read_text(encoding="utf-8").split('<section class="hero"')[1].split("</section>")[0]
    actions = hero.split('class="actions"')[1].split("</div>")[0]
    assert re.findall(r'<a [^>]*href="([^"]+)"', actions) == ["#waitlist", "try.html"]
    assert any(a.get("href") == "try.html" for a in parse("roi.html").find("a"))


# --- the same rules as the product ------------------------------------------------------------

@needs_node
def test_the_checked_in_core_is_what_the_build_script_makes():
    built = subprocess.run(["node", str(SITE / "scripts" / "build_try.mjs"), "--stdout"], capture_output=True,
                           check=True, timeout=120).stdout.decode("utf-8")
    assert CORE.replace("\r\n", "\n") == built, "run: node apps/landing/scripts/build_try.mjs"


@needs_node
@pytest.mark.parametrize("log", [APP_FIXTURE, LOGS / "plain.csv", LOGS / "day_first_semicolon.csv"],
                         ids=lambda p: p.name)
@pytest.mark.parametrize("order", ["month_first", "day_first"])
def test_app_and_site_give_the_same_numbers(log, order):
    script = ("(async()=>{const url=require('url');const fs=require('fs');"
              "const app=await import(url.pathToFileURL(process.argv[1]).href);const site=require(process.argv[2]);"
              "const text=fs.readFileSync(process.argv[3],'utf8');const run=c=>{const rows=c.parseDelimited(text);"
              "const h=c.findHeader(rows);const m=c.autoMap(rows[h]);return {h,m,r:c.analyze(rows,h,m,process.argv[4])};};"
              "process.stdout.write(JSON.stringify([run(app),run(site)]));})()")
    app, site = node(script, str(APP_RULES), str(SITE / "try-core.js"), str(log), order)
    assert app == site
    assert app["r"]["rowsRead"] > 0


# --- what the page adds on top: three causes, the longest stop, plain answers ------------------

@needs_node
def test_minutes_causes_and_longest_stop():
    got = page_result(LOGS / "plain.csv")
    assert got["problem"] is None
    r = got["result"]
    assert (r["stops"], r["rowsRead"], r["totalMinutes"]) == (11, 15, 262)
    assert [(c["machine"], c["reason"], c["count"], c["minutes"]) for c in got["causes"]] == [
        ("PAL", "Wrap empty", 2, 110), ("FILL", "Bowl low", 4, 105), ("CAP", "Cap jam", 3, 37)]
    assert got["causes"][0]["minutes"] == r["biggest"]["minutes"]
    longest = got["longest"]
    assert (longest["machine"], longest["minutes"], longest["row"]) == ("PAL", 90, 12)
    why = {s["row"]: s["reason"] for s in r["skipped"]}
    assert set(why) == {6, 7, 9, 11} and "no end" in why[7] and "ends before" in why[9]


@needs_node
def test_day_first_dates_and_decimal_commas_are_recognised():
    got = page_result(LOGS / "day_first_semicolon.csv")
    assert got["order"]["order"] == "day_first" and got["order"]["sure"] is True
    assert got["commas"] == 2
    assert got["result"]["totalMinutes"] == 12.5 + 7.5 + 30 + 30 + 10 + 4 + 4 + 10 + 65 + 20
    assert got["result"]["stops"] == 10
    assert got["longest"]["minutes"] == 65


@needs_node
def test_dates_that_read_both_ways_are_said_to_be_uncertain(tmp_path):
    log = tmp_path / "a.csv"
    log.write_text("Start,Minutes\n02/03/2026 06:00,5\n", encoding="utf-8")
    order = page_result(log)["order"]
    assert order["order"] == "month_first" and order["sure"] is False and "either way" in order["why"]


@needs_node
@pytest.mark.parametrize("text, mapping, kind, words", [
    ("Start,Minutes\n" + "".join(f"2026-01-01 0{i}:00,5\n" for i in range(9)), None, "few", "at least 10"),
    ("Machine,Reason,Count\nA,Jam,3\n", None, "columns", "stop start"),
    ("Start,Minutes\n" + "Monday,5\n" * 12, None, "times", "No stop could be read"),
    ("Start,Minutes\n", None, "times", "No stop could be read"),
], ids=["nine stops", "no time columns", "unreadable times", "empty"])
def test_too_little_gets_a_plain_answer(tmp_path, text, mapping, kind, words):
    log = tmp_path / "a.csv"
    log.write_text(text, encoding="utf-8")
    got = page_result(log, mapping)
    assert got["problem"]["kind"] == kind and words in got["problem"]["text"]
    assert not got["causes"] and got["longest"] is None


@needs_node
def test_the_sample_is_made_up_and_gives_a_full_result():
    script = ("const T=require(process.argv[1]);const rows=T.core.parseDelimited(T.SAMPLE);"
              "const h=T.core.findHeader(rows);const m=T.core.autoMap(rows[h]);"
              "process.stdout.write(JSON.stringify({title:rows[0][0],...T.summarize(rows,h,m,'month_first')}));")
    got = node(script, str(SITE / "try.js"))
    assert "made-up" in got["title"].lower()
    assert got["problem"] is None and len(got["causes"]) == 3 and got["result"]["skipped"]
