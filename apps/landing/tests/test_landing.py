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
    for step in ["Import your asset list", "See risk for every machine and part", "Plan replacements and spares"]:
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
    app = (ROOT / "apps" / "web" / "app" / "globals.css").read_text(encoding="utf-8")
    site = (SITE / "styles.css").read_text(encoding="utf-8")
    tokens = re.findall(r"(--color-[a-z-]+):\s*(#[0-9a-f]{6})", app)
    assert len(tokens) > 20
    for name, value in tokens:
        assert f"{name}: {value};" in site, name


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

def test_hero_preview_is_labelled_demo_data_with_a_pause_control(index):
    text = visible_text(index)
    assert "Demo data" in text
    assert "1756-L61" in text and "1756-ENBT" in text
    assert index.find("figure", **{"aria-labelledby": "console-cap"})
    toggle = index.find("button", **{"class": "console-toggle"})
    assert len(toggle) == 1 and toggle[0].get("aria-pressed") == "false"
    # The static HTML is the final state: every module lit, no risk row hidden.
    html = (SITE / "index.html").read_text(encoding="utf-8")
    assert "is-hidden" not in html
    assert html.count('class="slot is-on"') == 6


def test_reduced_motion_and_offscreen_pause_are_handled():
    css = (SITE / "styles.css").read_text(encoding="utf-8")
    js = (SITE / "main.js").read_text(encoding="utf-8")
    assert "@media (prefers-reduced-motion: reduce)" in css
    assert "prefers-reduced-motion: reduce" in js
    assert "IntersectionObserver" in js and "visibilitychange" in js
    assert "cancelAnimationFrame" in js


def test_product_tour_tabs_are_wired(index):
    # Brief 122 adds a second tablist (use cases), so look only inside the tour section.
    tour = Collector()
    tour.feed((SITE / "index.html").read_text(encoding="utf-8").split('id="tour"')[1].split("</section>")[0])
    tabs = tour.find("button", role="tab")
    names = ["dashboard", "assets", "manuals", "device", "review", "report", "walkdown"]
    assert [t["id"] for t in tabs] == [f"tab-{n}" for n in names]
    assert [t.get("aria-selected") for t in tabs] == ["true"] + ["false"] * (len(names) - 1)
    for tab in tabs:
        panel = index.find("div", id=tab["aria-controls"])
        assert len(panel) == 1 and panel[0].get("role") == "tabpanel"
        assert panel[0].get("aria-labelledby") == tab["id"]
    text = visible_text(index)
    for label in ["Risk dashboard", "Asset import", "Manuals", "Device page", "Review queue", "Reports", "Walkdown"]:
        assert label in text


def test_no_emoji_icons():
    html = (SITE / "index.html").read_text(encoding="utf-8")
    assert not re.search("[🌀-🫿☀-➿]", html)


# --- brief 68: every asset in the plant ----------------------------------------------------------

def test_page_still_covers_every_machine_and_part(index):
    text = visible_text(index)
    for phrase in ["asset list", "PLC projects", "OEM manuals", "every machine and part", "spare part"]:
        assert phrase in text, phrase
    html = (SITE / "index.html").read_text(encoding="utf-8")
    assert "PLC project files" not in re.search(r'name="description" content="([^"]+)"', html).group(1)


def test_hero_has_a_plant_asset_scene_in_its_final_static_state(index):
    text = visible_text(index)
    for machine in ["Atlas Copco", "GA37", "FANUC", "R-2000iC", "Haas", "VF-2", "Torque tool", "gauge"]:
        assert machine in text, machine
    rows = index.find("li", **{"class": "asset-row"})
    assert len(rows) == 5
    html = (SITE / "index.html").read_text(encoding="utf-8")
    assert "is-pending" not in html  # every pill shown without JS
    # The scene buttons let people switch by hand; they appear only when the script runs.
    scene_buttons = [a for t, a in index.tags if t == "button" and a.get("data-scene")]
    assert [b["data-scene"] for b in scene_buttons] == ["rack", "assets", "kpi"]
    assert [b.get("aria-pressed") for b in scene_buttons] == ["true", "false", "false"]
    assert "hidden" in index.find("div", **{"class": "scene-switch", "role": "group"})[0]
    caption = (SITE / "index.html").read_text(encoding="utf-8").split('id="console-cap"')[1].split("</figcaption>")[0]
    assert "asset" in caption and "Atlas Copco GA37" in caption


def test_scene_cycle_respects_reduced_motion_and_pause():
    js = (SITE / "main.js").read_text(encoding="utf-8")
    assert "SCENE_B" in js and "data-scene" in js
    css = (SITE / "styles.css").read_text(encoding="utf-8")
    assert "html:not(.js) .scene-assets" in css  # without JS only the rack scene shows, no overlap


def test_facts_strip_lists_every_source(index):
    strip = (SITE / "index.html").read_text(encoding="utf-8").split('class="facts-strip"')[1].split("</ul>")[0]
    text = re.sub(r"<[^>]+>", " ", strip)
    text = re.sub(r"\s+", " ", text)
    for fact in ["Any vendor", "IBM Maximo", "SAP PM", "Fiix", "PLC projects", "OEM manuals", "Read-only", "Every fact cited"]:
        assert fact in text, fact


def test_faq_covers_equipment_and_no_plc_files(index):
    text = visible_text(index)
    assert "Which equipment and vendors?" in text
    assert "We have no PLC files. Can we still use it?" in text


def test_tour_images_for_asset_import_and_manuals_exist(index):
    for name in ["tour-assets", "tour-manuals"]:
        imgs = [a for a in index.find("img") if a.get("src") == f"img/{name}.webp"]
        assert len(imgs) == 1, name
        assert (SITE / "img" / f"{name}-sm.webp").is_file()


# --- brief 76: the AI line engineer ----------------------------------------------------------------

def test_title_and_subhead_say_line_engineer(index):
    html = (SITE / "index.html").read_text(encoding="utf-8")
    title = re.search(r"<title>([^<]+)</title>", html).group(1)
    assert "AI partner for line owners" in title
    lede = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html.split('class="lede"')[1].split("</p>")[0]))
    for phrase in ["every machine and part", "troubleshoots faults with your manuals", "KPIs",
                   "what to fix or automate next", "the cost and the payback"]:
        assert phrase in lede, phrase


def capability_cards() -> list[str]:
    html = (SITE / "index.html").read_text(encoding="utf-8")
    section = html.split('id="capabilities"')[1].split("</section>")[0]
    return [re.sub(r"\s+", " ", c) for c in re.findall(r'<li class="cap[^"]*".*?</li>', section, re.S)]


def test_capabilities_has_six_cards_in_order():
    cards = capability_cards()
    assert len(cards) == 6
    heads = [re.sub(r"<[^>]+>", "", re.search(r"<h3>(.*?)</h3>", c).group(1)) for c in cards]
    assert heads == [
        "Every asset and part",
        "Troubleshooting with your manuals and history",
        "PLC, robot and MES data",
        "Line KPIs and top losses",
        "Improvement and automation proposals with ROI",
        "Parts and sensor sourcing",
    ]
    assert "lifecycle" in cards[0].lower() and "spares" in cards[0].lower()


def test_only_the_last_two_capabilities_are_coming_soon():
    cards = capability_cards()
    soon = ["Coming soon" in c for c in cards]
    assert soon == [False, False, False, False, True, True]
    for c in cards[4:]:
        assert 'class="cap is-soon reveal"' in c


def test_capabilities_card_for_plant_data_is_read_only_exports():
    text = re.sub(r"<[^>]+>", " ", capability_cards()[2]).lower()
    assert "read-only" in text and "export" in text


def test_hero_has_a_kpi_scene_pareto_to_fix_with_payback(index):
    html = (SITE / "index.html").read_text(encoding="utf-8")
    scene = html.split('class="console-body scene scene-kpi"')[1].split("<!-- /scene-kpi -->")[0]
    bars = re.findall(r'<li class="pareto-row"', scene)
    assert len(bars) == 5
    minutes = [int(m) for m in re.findall(r'<span class="pareto-min">(\d+) min</span>', scene)]
    assert len(minutes) == 5 and minutes == sorted(minutes, reverse=True)  # a Pareto: largest first
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", scene))
    assert "AI suggestion · needs review" in text
    assert "Payback" in text and "fixed calculator" in text.lower()
    assert "Coming soon" in text  # proposals are not shipped yet, the scene says so
    # The demo payback is arithmetic on the numbers shown: cost / (minutes recovered x cost per minute).
    cost = int(re.search(r'data-cost="(\d+)"', scene).group(1))
    rec = int(re.search(r'data-recovered="(\d+)"', scene).group(1))
    per_min = int(re.search(r'data-per-min="(\d+)"', scene).group(1))
    months = float(re.search(r'data-payback="([\d.]+)"', scene).group(1))
    assert round(cost / (rec * per_min), 1) == months
    assert f"{months} months" in text
    caption = html.split('id="console-cap"')[1].split("</figcaption>")[0]
    assert "three scenes" in caption and "downtime" in caption and "payback" in caption
    assert "html:not(.js) .scene-kpi" in (SITE / "styles.css").read_text(encoding="utf-8")


def test_scene_cycle_has_three_scenes():
    js = (SITE / "main.js").read_text(encoding="utf-8")
    assert "SCENE_C" in js and "kpi:" in js
    assert "renderKpi" in js


def test_trust_keeps_four_promises_and_adds_calculators(index):
    html = (SITE / "index.html").read_text(encoding="utf-8")
    trust = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.split('id="trust"')[1].split("</section>")[0])).lower()
    for promise in ["read-only", "every fact cited", "a person", "fixed calculators", "ai suggestion · needs review"]:
        assert promise in trust, promise


def test_faq_answers_plc_and_mes_connection(index):
    html = (SITE / "index.html").read_text(encoding="utf-8")
    item = html.split("Does it connect to our PLCs or MES?")[1].split("</details>")[0]
    answer = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", item)).lower()
    assert "export" in answer and "today" in answer
    assert "read-only connector" in answer and "later" in answer


def test_waitlist_unchanged(index):
    assert len(index.find("form", name="waitlist")) == 1
    text = visible_text(index)
    assert "Join the waitlist" in text
