"""Static checks for the racklore.ai landing page (briefs 58, 62, 68 and 76).

The site is plain HTML + CSS + one small same-origin script, no build step, so these tests read the files directly.
Run: pytest apps/landing
"""

from __future__ import annotations

import re
import tomllib
from html.parser import HTMLParser
from pathlib import Path

import pytest

SITE = Path(__file__).resolve().parents[1]
ROOT = SITE.parents[1]
PAGES = ["index.html", "thanks.html", "404.html", "pricing.html", "security.html", "integrators.html"]


class Collector(HTMLParser):
    """Collects every start tag with its attributes, plus visible text."""

    def __init__(self) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.text: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        if tag in ("style", "script"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in ("style", "script"):
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.text.append(data)

    def find(self, tag: str, **attrs: str) -> list[dict[str, str | None]]:
        return [
            a for t, a in self.tags
            if t == tag and all(a.get(k) == v for k, v in attrs.items())
        ]


def parse(name: str) -> Collector:
    c = Collector()
    c.feed((SITE / name).read_text(encoding="utf-8"))
    return c


@pytest.fixture(scope="module")
def index() -> Collector:
    return parse("index.html")


def visible_text(c: Collector) -> str:
    return re.sub(r"\s+", " ", " ".join(c.text))


# --- structure -------------------------------------------------------------

@pytest.mark.parametrize("page", PAGES)
def test_pages_have_lang_title_viewport(page):
    c = parse(page)
    assert c.find("html")[0].get("lang") == "en"
    assert c.find("meta", name="viewport")
    # 404.html is served at any path, so it uses root-relative links.
    href = "/styles.css" if page == "404.html" else "styles.css"
    assert c.find("link", rel="stylesheet", href=href)
    assert len(c.find("h1")) == 1


def test_index_has_every_section(index):
    ids = {a.get("id") for _, a in index.tags if a.get("id")}
    for section in ["capabilities", "problem", "how", "tour", "trust", "who", "faq", "waitlist"]:
        assert section in ids, section


def test_hero_promise(index):
    html = (SITE / "index.html").read_text(encoding="utf-8")
    h1 = re.sub(r"<[^>]+>", "", re.search(r"<h1[^>]*>(.*?)</h1>", html, re.S).group(1))
    assert h1 == "Run your line from one place."


def test_how_it_works_has_three_steps(index):
    text = visible_text(index)
    for step in ["Connect, or start from files", "See what stopped, and why", "Fix it, and keep the fix"]:
        assert step in text


def test_faq_covers_security_air_gap_vendors(index):
    text = visible_text(index).lower()
    assert "air-gapped" in text
    assert "security" in text
    assert "which equipment and vendors" in text


# --- waitlist form -----------------------------------------------------------

def test_waitlist_form_is_a_netlify_form_with_honeypot(index):
    forms = index.find("form", name="waitlist")
    assert len(forms) == 1
    form = forms[0]
    assert form.get("method", "").lower() == "post"
    assert form.get("data-netlify") == "true"
    assert form.get("netlify-honeypot") == "bot-field"
    assert form.get("action") == "thanks.html"
    assert index.find("input", type="hidden", name="form-name", value="waitlist")
    assert index.find("input", name="bot-field")


def test_waitlist_fields_are_labelled_and_required(index):
    fields = {
        "name": "input", "email": "input", "company": "input",
        "role": "select", "plants": "select",
    }
    labels = {a.get("for") for a in index.find("label")}
    for name, tag in fields.items():
        found = index.find(tag, name=name)
        assert len(found) == 1, name
        attrs = found[0]
        assert "required" in attrs, name
        assert attrs.get("id") in labels, name
    assert index.find("input", name="email")[0].get("type") == "email"


def test_thank_you_page_exists():
    text = visible_text(parse("thanks.html"))
    assert "on the list" in text.lower()


# --- privacy, speed, assets -----------------------------------------------

@pytest.mark.parametrize("page", PAGES)
def test_only_own_script_no_trackers_or_third_party_requests(page):
    c = parse(page)
    scripts = c.find("script")
    if page == "index.html":
        # One deferred same-origin script; CSP forbids inline script, so every <script> needs a src.
        assert scripts == [{"src": "main.js", "defer": None}]
    else:
        assert scripts == []
    for tag, attrs in c.tags:
        assert "style" not in attrs, (tag, "inline style is blocked by the CSP")
        for key in ("src", "href", "srcset"):
            value = attrs.get(key) or ""
            if tag == "a" and key == "href":
                continue  # outbound links are fine, they load nothing
            assert not re.search(r"(https?:)?//", value), (tag, value)


def test_script_makes_no_network_requests():
    js = (SITE / "main.js").read_text(encoding="utf-8")
    for api in ["fetch(", "XMLHttpRequest", "sendBeacon", "WebSocket", "EventSource", "import(", "localStorage", "document.cookie"]:
        assert api not in js, api


def test_css_loads_nothing_from_other_hosts():
    css = (SITE / "styles.css").read_text(encoding="utf-8")
    assert "@import" not in css
    for url in re.findall(r"url\(([^)]+)\)", css):
        assert "//" not in url, url


def test_fonts_are_self_hosted_subset_and_swap():
    css = (SITE / "styles.css").read_text(encoding="utf-8")
    faces = re.findall(r"@font-face\s*{([^}]*)}", css)
    families = {re.search(r'font-family:\s*"([^"]+)"', f).group(1) for f in faces}
    assert families == {"Space Grotesk Variable", "Inter Variable", "JetBrains Mono Variable"}
    for face in faces:
        assert "font-display: swap" in face
        src = re.search(r'url\("?([^")]+)', face).group(1)
        assert src.startswith("fonts/") and "subset" in src, src
        assert (SITE / src).is_file(), src
        assert (SITE / src).stat().st_size < 40_000, src
    for licence in ["OFL.txt", "OFL-SpaceGrotesk.txt", "OFL-JetBrainsMono.txt"]:
        assert (SITE / "fonts" / licence).is_file(), licence


def test_images_exist_and_have_alt_and_size(index):
    imgs = index.find("img")
    assert len(imgs) >= 5
    for attrs in imgs:
        assert attrs.get("alt"), attrs
        assert attrs.get("width") and attrs.get("height"), attrs
        assert (SITE / attrs["src"]).is_file(), attrs["src"]
        for part in (attrs.get("srcset") or "").split(","):
            if part.strip():
                assert (SITE / part.split()[0]).is_file(), part


def test_color_tokens_match_the_web_app():
    app = dict(re.findall(r"(--color-[a-z-]+):\s*(#[0-9a-f]{6})", (ROOT / "apps/web/app/globals.css").read_text(encoding="utf-8")))
    site = dict(re.findall(r"(--color-[a-z-]+):\s*(#[0-9a-f]{6})", (SITE / "styles.css").read_text(encoding="utf-8")))
    assert {k: v for k, v in site.items() if k in app and app[k] != v} == {}


def test_netlify_config_publishes_the_folder_without_a_build():
    cfg = tomllib.loads((SITE / "netlify.toml").read_text(encoding="utf-8"))
    assert cfg["build"]["publish"] == "."
    headers = {h["for"]: h["values"] for h in cfg["headers"]}
    csp = headers["/*"]["Content-Security-Policy"]
    assert "script-src 'self'" in csp
    assert "unsafe-inline" not in csp and "unsafe-eval" not in csp
    # only the site itself and the Racklore API (public part lookup); no wildcards
    assert "connect-src 'self' https://controls-lifecycle-api-staging.onrender.com" in csp and "*" not in csp


# --- copy rules --------------------------------------------------------------

HYPE = [
    "revolutionary", "revolutionize", "game-changing", "game changer", "cutting-edge",
    "seamless", "seamlessly", "world-class", "best-in-class", "next-generation",
    "unleash", "supercharge", "disrupt", "magic", "effortless", "10x", "trusted by",
    "industry-leading", "state-of-the-art", "powerful",
]


@pytest.mark.parametrize("page", PAGES)
def test_copy_has_no_hype_words_or_exclamation_marks(page):
    text = visible_text(parse(page)).lower()
    for word in HYPE:
        assert not re.search(rf"\b{re.escape(word)}\b", text), word
    assert "!" not in text


def test_no_customer_or_number_claims(index):
    text = visible_text(index).lower()
    # The only "customers" on the home page are the nav and footer links to the Customers page (brief 132).
    links = sum(1 for tag, a in index.tags if tag == "a" and a.get("href") == "customers.html")
    assert text.count("customers") == links, "the word is allowed only as the link to the Customers page"
    for claim in ["trusted by", "% less", "% fewer", "saved $", "plants use"]:
        assert claim not in text, claim


def test_vendor_names_are_full(index):
    text = visible_text(index)
    for vendor in ["Rockwell Automation", "Siemens", "Mitsubishi Electric"]:
        assert vendor in text
    assert not re.search(r"Rockwell(?! Automation)", text)
    assert not re.search(r"Mitsubishi(?! Electric)", text)


def test_never_says_ai_decides_compatibility(index):
    text = visible_text(index).lower()
    assert "ai suggestion · needs review" in text
    assert not re.search(r"ai (decides|confirms|approves)", text)


# --- brief 62: hero preview, product tour, motion ----------------------------------------------

def test_every_product_picture_is_labelled_demo_data(index):
    html = (SITE / "index.html").read_text(encoding="utf-8")
    for section in ("overview", "tour"):
        assert "demo data" in html.split(f'id="{section}"')[1].split("</section>")[0].lower(), section
    shots = [a for a in index.find("img") if not a["src"].startswith("img/photo-")]
    assert len(shots) >= 8 and all(a.get("loading") == "lazy" for a in shots)


def test_reduced_motion_is_handled():
    css = (SITE / "styles.css").read_text(encoding="utf-8")
    js = (SITE / "main.js").read_text(encoding="utf-8")
    assert "@media (prefers-reduced-motion: reduce)" in css
    assert "prefers-reduced-motion: reduce" in js and "IntersectionObserver" in js


def test_product_tour_tabs_are_wired(index):
    # Brief 122 adds a second tablist (use cases), so look only inside the tour section.
    tour = Collector()
    tour.feed((SITE / "index.html").read_text(encoding="utf-8").split('id="tour"')[1].split("</section>")[0])
    tabs = tour.find("button", role="tab")
    names = ["live", "stop", "losses", "handover", "ideas", "spares"]
    assert [t["id"] for t in tabs] == [f"tab-{n}" for n in names]
    assert [t.get("aria-selected") for t in tabs] == ["true"] + ["false"] * (len(names) - 1)
    for tab in tabs:
        panel = index.find("div", id=tab["aria-controls"])
        assert len(panel) == 1 and panel[0].get("role") == "tabpanel"
        assert panel[0].get("aria-labelledby") == tab["id"]
    text = visible_text(index)
    for label in ["Live", "A stop, on a phone", "Losses", "Shift handover", "Fixes", "Spares"]:
        assert label in text


def test_no_emoji_icons():
    html = (SITE / "index.html").read_text(encoding="utf-8")
    assert not re.search("[🌀-🫿☀-➿]", html)


# --- brief 68: every asset in the plant ----------------------------------------------------------

def test_page_still_covers_every_machine_and_part(index):
    text = visible_text(index)
    for phrase in ["asset list", "PLC projects", "OEM manuals", "Every machine, module and spare"]:
        assert phrase in text, phrase
    html = (SITE / "index.html").read_text(encoding="utf-8")
    assert "PLC project files" not in re.search(r'name="description" content="([^"]+)"', html).group(1)


def test_facts_strip_lists_every_source(index):
    strip = (SITE / "index.html").read_text(encoding="utf-8").split('class="facts-strip"')[1].split("</ul>")[0]
    text = re.sub(r"<[^>]+>", " ", strip)
    text = re.sub(r"\s+", " ", text)
    for fact in ["OPC UA", "MQTT", "SQL", "Stop logs", "asset lists", "PLC projects", "English and Spanish", "Read-only", "Every fact cited"]:
        assert fact in text, fact


def test_faq_covers_equipment_and_no_plc_files(index):
    text = visible_text(index)
    assert "Which equipment and vendors?" in text
    assert "We have no PLC files. Can we still use it?" in text


# --- brief 76: the AI line engineer ----------------------------------------------------------------

def test_title_and_subhead_say_line_engineer(index):
    html = (SITE / "index.html").read_text(encoding="utf-8")
    title = re.search(r"<title>([^<]+)</title>", html).group(1)
    assert "AI partner for line owners" in title
    lede = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html.split('class="lede"')[1].split("</p>")[0]))
    for phrase in ["reads your line live", "which machine stopped and why", "what fixed it last time", "never writes to a machine"]:
        assert phrase in lede, phrase


def capability_cards() -> list[str]:
    html = (SITE / "index.html").read_text(encoding="utf-8")
    section = html.split('id="capabilities"')[1].split("</section>")[0]
    return [re.sub(r"\s+", " ", c) for c in re.findall(r'<li class="cap[^"]*".*?</li>', section, re.S)]


def test_capabilities_has_six_cards_in_order():
    cards = capability_cards()
    assert len(cards) == 6
    heads = [re.sub(r"<[^>]+>", "", re.search(r"<h3>(.*?)</h3>", c).group(1)) for c in cards]
    assert heads == ["The line as it runs", "The fix that worked last time", "Reasons from the people who were there",
                     "OEE you can check", "What to fix next, and what it pays", "Parts before they fail"]
    assert "lifecycle" in cards[5].lower() and "on your shelf" in cards[5]
    assert "coming soon" not in " ".join(cards).lower()


def test_trust_keeps_four_promises_and_adds_calculators(index):
    html = (SITE / "index.html").read_text(encoding="utf-8")
    trust = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.split('id="trust"')[1].split("</section>")[0])).lower()
    for promise in ["read-only", "every fact cited", "a person", "fixed calculators", "ai suggestion · needs review"]:
        assert promise in trust, promise


def test_faq_answers_plc_and_mes_connection(index):
    html = (SITE / "index.html").read_text(encoding="utf-8")
    item = html.split("Does it connect to our PLCs or MES?")[1].split("</details>")[0]
    answer = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", item)).lower()
    assert "yes, read-only" in answer and "files alone" in answer
    for source in ("opc ua", "mqtt", "sql database", "historian"):
        assert source in answer, source


def test_waitlist_unchanged(index):
    assert len(index.find("form", name="waitlist")) == 1
    text = visible_text(index)
    assert "Join the waitlist" in text


# --- Dec 30, 2026: the page tells what the product does today ------------------------------------------

def test_every_link_to_our_own_site_leads_somewhere():
    """The hero linked to /try, which was never on this site."""
    for page in sorted(SITE.glob("*.html")):
        for a in parse(page.name).find("a"):
            href = (a.get("href") or "").split("?")[0]
            if not href or re.match(r"[a-z]+:", href):
                continue
            path, _, frag = href.partition("#")
            target = page if not path else SITE / ("index.html" if path == "/" else path.strip("/"))
            target = target / "index.html" if target.is_dir() else target
            assert target.is_file(), (page.name, href)
            if frag and target.name != "404.html":
                assert f'id="{frag}"' in target.read_text(encoding="utf-8"), (page.name, href)


def test_the_page_says_what_has_not_happened_yet(index):
    text = visible_text(index)
    assert "Has it run on a real plant?" in text and "simulated equipment only" in text
    assert "We have no customer data yet" in text


def test_live_sources_on_the_site_are_ones_the_collector_reads():
    """A page may not promise a source we have no reader for, nor deny one we have."""
    reads = {p.name for p in (ROOT / "services/collector/src/collector").iterdir()}
    assert {"opcua", "mqtt", "sql"} <= reads
    for page in ("index.html", "security.html"):
        text = visible_text(parse(page))
        assert "OPC UA" in text and "MQTT" in text and "Not today" not in text, page
