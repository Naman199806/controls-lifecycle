"""Brief 388 in a real browser, served with netlify.toml's own headers: no request after the page has loaded, no
console error, no page wider than the screen, a one-page PDF. Needs playwright and its Chromium (CI job `site`).
Run: pytest apps/landing
"""
from __future__ import annotations

import io
import os
import re
import threading
import tomllib
import zipfile
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest

from test_landing import SITE

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    if os.environ.get("CI"):
        raise  # in CI a skipped proof is no proof
    pytest.skip("playwright is not installed", allow_module_level=True)

LOGS = SITE / "tests" / "fixtures" / "try_logs"
HEADERS = next(h["values"] for h in tomllib.loads((SITE / "netlify.toml").read_text(encoding="utf-8"))["headers"]
               if h["for"] == "/*")


class Handler(SimpleHTTPRequestHandler):
    def end_headers(self):
        for k, v in HEADERS.items():
            self.send_header(k, v)
        super().end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def base():
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=str(SITE)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def page(browser, base):
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    pg = context.new_page()
    pg.errors = []
    pg.on("console", lambda m: m.type in ("error", "warning") and pg.errors.append(m.text))
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.goto(f"{base}/try.html", wait_until="load")
    pg.evaluate("document.fonts.ready.then(() => true)")
    pg.wait_for_load_state("networkidle")
    pg.requests = []
    context.on("request", lambda r: pg.requests.append(r.url))
    yield pg
    assert pg.errors == []
    context.close()


def xlsx(rows: list[list[str]]) -> bytes:
    cell = lambda r, c, v: f'<c r="{chr(65 + c)}{r}" t="inlineStr"><is><t>{v}</t></is></c>'
    body = "".join(f'<row r="{i}">{"".join(cell(i, j, v) for j, v in enumerate(row))}</row>'
                   for i, row in enumerate(rows, 1))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/worksheets/sheet1.xml", f"<worksheet><sheetData>{body}</sheetData></worksheet>")
    return out.getvalue()


def test_no_request_at_all_after_the_page_has_loaded(page):
    page.get_by_role("button", name="Use the sample").click()
    page.locator("#try-result").wait_for()
    assert "made-up sample" in page.locator("#try-provenance").text_content()

    page.locator("#try-file").set_input_files(str(LOGS / "plain.csv"))
    page.get_by_text("262", exact=True).wait_for()
    assert "your file" in page.locator("#try-provenance").text_content()

    rows = [["Machine", "Start", "Minutes"]] + [["A", f"2026-01-01 {h:02d}:00", "5"] for h in range(12)]
    page.locator("#try-file").set_input_files(
        files=[{"name": "log.xlsx", "mimeType": "application/octet-stream", "buffer": xlsx(rows)}])
    page.locator("#try-stat-total", has_text="60").wait_for()

    data = page.evaluate_handle(
        "() => { const d = new DataTransfer(); d.items.add(new File([`Start,Minutes\\n2026-01-01 08:00,5`], 'd.csv'));"
        " return d; }")
    page.dispatch_event("#try-drop", "drop", {"dataTransfer": data})
    page.locator("#try-problem", has_text="at least 10").wait_for()
    assert page.locator("#try-result").is_hidden()

    page.emulate_media(media="print")
    page.wait_for_timeout(300)
    page.evaluate("document.fonts.ready.then(() => true)")
    assert page.requests == []


def test_the_person_can_correct_the_columns_and_the_date_order(page):
    text = "When,Back,Where\n" + "".join(f"0{i}/02/2026 06:00,0{i}/02/2026 06:30,A\n" for i in range(1, 10))
    text += "01/03/2026 06:00,01/03/2026 06:10,A\n"
    page.locator("#try-file").set_input_files(files=[{"name": "a.csv", "mimeType": "text/csv", "buffer": text.encode()}])
    page.locator("#try-problem", has_text="stop start").wait_for()
    page.get_by_label("Stop start").select_option(label="When")
    page.get_by_label("Stop end").select_option(label="Back")
    page.get_by_label("Machine").select_option(label="Where")
    page.locator("#try-stat-total", has_text="280").wait_for()
    assert "either way" in page.locator("#try-read").text_content()
    page.get_by_label("Date order").select_option("day_first")
    assert "2026-02-01" in page.locator("#try-read").text_content()


def test_what_was_left_out_is_listed_with_the_reason(page):
    page.locator("#try-file").set_input_files(str(LOGS / "plain.csv"))
    left = page.locator("#try-skipped")
    left.wait_for()
    for words in ("no end time", "ends before it starts", "the same as row"):
        assert words in left.text_content()


def test_the_saved_page_is_one_page_and_says_where_it_was_worked_out(page):
    long_reason = "a very long reason " * 30
    text = "Machine,Start,Minutes,Reason\n" + "".join(
        f"M{i % 4},2026-01-{i % 27 + 1:02d} 06:00,{i % 50 + 1},{long_reason}{i % 4}\n" for i in range(400))
    text += "".join(f"M,bad{i},1,x\n" for i in range(300))
    page.locator("#try-file").set_input_files(files=[{"name": "a.csv", "mimeType": "text/csv", "buffer": text.encode()}])
    page.locator("#try-result").wait_for()
    pdf = page.pdf(format="A4", print_background=True)
    assert len(re.findall(rb"/Type\s*/Page\b", pdf)) == 1
    page.emulate_media(media="print")
    assert page.locator("#try-provenance").is_visible()
    assert "Calculated in your browser from your file" in page.locator("#try-provenance").text_content()


def test_file_text_is_shown_as_text(page):
    text = "Machine,Start,Minutes\n" + "<img src=x onerror=alert(1)>,2026-01-01 06:00,5\n" * 1
    text += "".join(f"<b>M</b>,2026-01-02 {h:02d}:00,5\n" for h in range(10))
    page.locator("#try-file").set_input_files(files=[{"name": "a.csv", "mimeType": "text/csv", "buffer": text.encode()}])
    page.locator("#try-result").wait_for()
    assert page.locator("#try-result img, #try-result b").count() == 0
    assert page.requests == []


def test_the_minutes_go_to_the_roi_page_only_when_asked(page):
    page.locator("#try-file").set_input_files(str(LOGS / "plain.csv"))
    page.get_by_role("link", name="Use these minutes on the cost calculator").click()
    page.wait_for_url("**/roi.html#*")
    assert page.url.endswith("roi.html#minutes_to_fix=23.8")
    assert page.locator("#minutes_to_fix").input_value() == "23.8"
    assert page.locator("#roi-from-try").is_visible()


@pytest.mark.parametrize("width", [390, 768, 1440])
def test_nothing_is_wider_than_the_screen(page, width):
    page.set_viewport_size({"width": width, "height": 900})
    wide = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
    assert page.evaluate(wide) <= 0, "empty page"
    page.locator("#try-file").set_input_files(
        files=[{"name": "a.csv", "mimeType": "text/csv", "buffer": (
            "Machine,Start,Minutes,Reason," + ",".join(f"Extra column {i}" for i in range(12)) + "\n"
            + "".join(f"{'M' * 60},2026-01-01 {h:02d}:00,5,{'r' * 90},{'x,' * 12}\n" for h in range(12))
            + "Z,bad,1,y\n").encode()}])
    page.locator("#try-result").wait_for()
    assert page.evaluate(wide) <= 0, "with a result"
