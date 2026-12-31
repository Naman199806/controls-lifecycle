"""Brief 390: half as long on a phone. The order of the home page, a three-field form, a one-row menu, copy that
matches the product, and a budget measured in a real browser. Run: pytest apps/landing
"""
from __future__ import annotations

import gzip
import io
import os
import re
import threading
from functools import partial
from http.server import ThreadingHTTPServer

import pytest

from test_landing import SITE, parse, visible_text
from test_redesign import ALL_PAGES, NAV, collect, html, strip

PAGES = [*ALL_PAGES, "design-partner.html", "roi.html"]
INDEX = html("index.html")
MAIN = INDEX.split('<main id="main">')[1].split("</main>")[0]


# --- the home page ------------------------------------------------------------------------------------------------

def test_the_sections_follow_a_line_owners_questions():
    """What is it, what does it look like, does it work, what does it take, is it safe, what does it cost, start."""
    ids = re.findall(r'<section[^>]*?\sid="([^"]+)"', MAIN)
    assert ids == ["top", "overview", "capabilities", "tour", "validated", "how", "trust", "cost", "faq", "waitlist"]


def test_each_promise_is_said_once_or_twice():
    text = visible_text(parse("index.html")).lower()
    assert text.count("read-only") <= 4  # it was said seven times
    links = [strip(a) for a in re.findall(r'<a [^>]*href="#waitlist"[^>]*>(.*?)</a>', MAIN, re.S)]
    assert links == ["Join the waitlist"]  # the hero; the header has the other one


def test_what_the_removed_sections_answered_is_still_there():
    text = visible_text(parse("index.html"))
    for answer in ["The same stop comes back because nobody wrote down the fix",  # The problem
                   "Line owners", "Maintenance", "Controls engineers",  # Use cases
                   "downtime minutes recovered per line per month",
                   "First line free for 30 days", "priced per line"]:  # cost
        assert answer in text, answer
    for href in ["proof.html#fix-first", "proof.html#impact", "proof.html#back-up-time", "about.html",
                 "security.html", "pricing.html"]:
        assert f'href="{href}"' in MAIN, href
    assert "founder" in visible_text(parse("about.html"))  # Company


# --- the form ----------------------------------------------------------------------------------------------------

def waitlist_form() -> str:
    return INDEX.split('name="waitlist"')[1].split("</form>")[0]


def test_the_form_asks_three_things():
    c = collect("<form " + waitlist_form())
    asked = [a["name"] for t, a in c.tags
             if t in ("input", "select", "textarea") and a.get("type") != "hidden" and a.get("name") != "bot-field"]
    assert asked == ["name", "email", "company"]
    assert "Plant or company" in strip("<" + waitlist_form())
    hidden = {a["name"] for a in c.find("input", type="hidden")}
    assert {"role", "plants", "referral"} <= hidden, "Netlify drops a field the form does not declare"


def test_role_and_plants_are_asked_after_and_are_optional():
    c = parse("thanks.html")
    form = c.find("form", name="waitlist-more")[0]
    assert form["method"] == "POST" and form["action"] == "thanks.html#saved"
    assert "data-netlify" not in form, "the waitlist form is defined once, on the home page"
    assert c.find("input", type="hidden", name="form-name", value="waitlist")
    assert c.find("input", name="bot-field")
    for name in ("role", "plants"):
        assert "required" not in c.find("select", name=name)[0]
    assert "required" in c.find("input", name="email")[0]  # how the answer finds its sign-up
    assert 'action="thanks.html#more"' in INDEX
    assert re.search(r"#more[^{}]*{[^}]*display:\s*none", html("styles.css"))


# --- the menu ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("page", PAGES)
def test_every_page_has_the_same_menu_that_works_without_script(page):
    head = html(page).split("<header")[1].split("</header>")[0]
    menu = head.split('<details class="menu">')[1].split("</details>")[0]
    assert strip(re.search(r"<summary>(.*?)</summary>", menu, re.S).group(1)) == "Menu"
    links = lambda block: re.findall(r'<a ([^>]*)>(.*?)</a>', block, re.S)
    nav = head.split('class="site-nav"')[1].split("</nav>")[0]
    assert links(menu) == links(nav)
    assert [strip(t) for _, t in links(menu)] == NAV


# --- the words ----------------------------------------------------------------------------------------------------

def test_no_page_says_what_is_no_longer_true():
    gone = {
        "design-partner.html": ["published price", "exports and data"],
        "index.html": ["ask on the waitlist form"],
        "about.html": ["Three providers", "email link or Google sign-in."],
        "customers.html": ["Plants like yours, in their own words"],
        "integrators.html": ["help the plant export its PLC project"],
        "pricing.html": ["drop the files you already have"],
        "thanks.html": ["to talk about a pilot"],
        "404.html": ["has everything about"],
    }
    for page, phrases in gone.items():
        for phrase in phrases:
            assert phrase not in visible_text(parse(page)), (page, phrase)


@pytest.mark.parametrize("page", ["design-partner.html", "integrators.html", "pricing.html", "roi.html", "testing.html"])
def test_pages_say_the_line_can_be_read_live(page):
    assert re.search(r"\blive\b", visible_text(parse(page)).lower().replace("live customer line", ""))


def test_security_page_lists_every_live_source_we_read():
    table = html("security.html").split("<tbody>")[1].split("</tbody>")[0]
    for source in ["File upload", "OPC UA", "MQTT", "SQL database", "Historian", "PLC", "CMMS"]:
        assert source in strip(table), source


# --- the budget, in a real browser -------------------------------------------------------------------------------

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None


class Gzipped:
    """Netlify compresses text on the way out; the local server has to, or the budget counts what nobody downloads."""

    def send_head(self):
        path = self.translate_path(self.path)
        if os.path.isdir(path):
            path = os.path.join(path, "index.html")
        if not path.endswith((".html", ".css", ".js", ".svg")) or not os.path.isfile(path):
            return super().send_head()
        with open(path, "rb") as f:
            body = gzip.compress(f.read())
        self.send_response(200)
        self.send_header("Content-Type", self.guess_type(path))
        self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        return io.BytesIO(body)


@pytest.fixture(scope="module")
def base():
    if sync_playwright is None:
        if os.environ.get("CI"):
            pytest.fail("playwright is not installed: in CI a skipped proof is no proof")
        pytest.skip("playwright is not installed")
    from test_try_browser import Handler

    handler = type("Netlify", (Gzipped, Handler), {})
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(handler, directory=str(SITE)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture(scope="module")
def browser(base):
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


PHONE = {"viewport": {"width": 390, "height": 844}, "device_scale_factor": 3, "is_mobile": True, "has_touch": True}


def scroll_through(page):
    """Everything that loads or grows on the way down has done so."""
    page.evaluate("""async () => {
      for (let y = 0; y < document.body.scrollHeight; y += 600) {
        window.scrollTo({top: y, behavior: "instant"});
        await new Promise((r) => setTimeout(r, 30));
      }
    }""")
    page.wait_for_load_state("networkidle")


@pytest.mark.parametrize("width,most", [(390, 9500), (1440, 8000)])
def test_the_home_page_is_short(browser, base, width, most):
    context = browser.new_context(**(PHONE if width == 390 else {"viewport": {"width": width, "height": 900}}))
    page = context.new_page()
    page.goto(base + "/index.html")
    scroll_through(page)
    height = page.evaluate("document.documentElement.scrollHeight")
    context.close()
    assert height <= most, height


def test_first_load_on_a_phone_is_light_fast_and_still(browser, base):
    """Slow 4G as Lighthouse has it (150 ms, 1.6 Mbit/s down, a CPU four times slower)."""
    context = browser.new_context(**PHONE)
    page = context.new_page()
    cdp = context.new_cdp_session(page)
    sizes: list[int] = []
    cdp.on("Network.loadingFinished", lambda e: sizes.append(e["encodedDataLength"]))
    cdp.send("Network.enable")
    cdp.send("Network.emulateNetworkConditions", {"offline": False, "latency": 150,
                                                  "downloadThroughput": 1_600_000 / 8, "uploadThroughput": 750_000 / 8})
    cdp.send("Emulation.setCPUThrottlingRate", {"rate": 4})
    page.add_init_script("""
      window.__lcp = 0; window.__cls = 0;
      new PerformanceObserver((l) => { for (const e of l.getEntries()) window.__lcp = e.startTime; })
        .observe({type: "largest-contentful-paint", buffered: true});
      new PerformanceObserver((l) => { for (const e of l.getEntries()) if (!e.hadRecentInput) window.__cls += e.value; })
        .observe({type: "layout-shift", buffered: true});
    """)
    page.goto(base + "/index.html", wait_until="load")
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(500)
    lcp, cls, total = page.evaluate("window.__lcp"), page.evaluate("window.__cls"), sum(sizes)
    context.close()
    print(f"first load {total} bytes, LCP {lcp:.0f} ms, CLS {cls:.4f}")
    assert total < 250_000, total
    assert 0 < lcp < 2000, lcp
    assert cls <= 0.02, cls


WIDE = """() => [...document.querySelectorAll("body *")].filter((el) => {
  const r = el.getBoundingClientRect();
  if (!r.width || r.right <= document.documentElement.clientWidth + 0.5) return false;
  for (let p = el.parentElement; p && p !== document.body; p = p.parentElement)
    if (["auto", "scroll", "hidden"].includes(getComputedStyle(p).overflowX)) return false;
  return true;
}).slice(0, 5).map((el) => el.tagName + "." + el.getAttribute("class"))"""


@pytest.mark.parametrize("width", [320, 390, 768])
def test_no_page_is_wider_than_the_screen_and_none_logs_an_error(browser, base, width):
    context = browser.new_context(viewport={"width": width, "height": 800})
    page = context.new_page()
    errors: list[str] = []
    page.on("console", lambda m: m.type == "error" and errors.append(f"{page.url}: {m.text}"))
    page.on("pageerror", lambda e: errors.append(f"{page.url}: {e}"))
    for name in PAGES:
        page.goto(f"{base}/{name}")
        scroll_through(page)
        assert page.evaluate(WIDE) == [], name
        assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"), name
    context.close()
    assert errors == []


@pytest.mark.parametrize("width", [320, 390])
def test_the_header_is_one_row_and_the_menu_opens_without_script(browser, base, width):
    context = browser.new_context(viewport={"width": width, "height": 800}, java_script_enabled=False)
    page = context.new_page()
    page.goto(base + "/index.html")
    assert page.locator(".site-header").bounding_box()["height"] <= 72
    link = page.locator(".menu a", has_text="Security")
    assert not link.is_visible() and not page.locator(".site-nav").is_visible()
    page.locator(".menu summary").click()
    assert link.is_visible()
    link.click()
    page.wait_for_url("**/security.html")
    context.close()


def test_a_wrong_field_is_named_in_words_next_to_it(browser, base):
    context = browser.new_context(**PHONE)
    page = context.new_page()
    page.goto(base + "/index.html")
    form = page.locator("form[name=waitlist]")
    form.locator("button[type=submit]").click()
    for field, words in [("name", "Enter your name."), ("email", "Enter your work email."),
                         ("company", "Enter your plant or company.")]:
        assert page.locator(f"#{field}-error").inner_text() == words
        assert page.locator(f"#{field}").get_attribute("aria-invalid") == "true"
        assert page.locator(f"#{field}").get_attribute("aria-describedby") == f"{field}-error"
    assert page.evaluate("document.activeElement.id") == "name"
    page.fill("#email", "not-an-address")
    form.locator("button[type=submit]").click()
    assert "like name@company.com" in page.locator("#email-error").inner_text()
    page.fill("#name", "Sample Person")
    assert not page.locator("#name-error").is_visible()
    context.close()


def test_the_thank_you_page_asks_the_rest_only_after_the_waitlist(browser, base):
    context = browser.new_context(viewport={"width": 390, "height": 844})
    page = context.new_page()
    page.goto(base + "/thanks.html")
    assert not page.locator("#more").is_visible() and not page.locator("#saved").is_visible()
    page.goto(base + "/thanks.html#more")
    assert page.locator("#more").is_visible()
    page.goto(base + "/thanks.html#saved")
    assert page.locator("#saved").is_visible() and not page.locator("#more").is_visible()
    context.close()


@pytest.mark.parametrize("name,tag", [("HEADER", "header"), ("FOOTER", "footer")])
def test_the_script_that_writes_the_proof_page_has_the_same_header_and_footer(name, tag):
    """scripts/public_proof/page.py rewrites proof.html; an old copy there would bring the old menu back."""
    script = (SITE.parents[1] / "scripts" / "public_proof" / "page.py").read_text(encoding="utf-8")
    written = script.split(f'{name} = """')[1].split('"""')[0].strip()
    assert written == re.search(rf"<{tag} .*?</{tag}>", html("proof.html"), re.S).group(0)
