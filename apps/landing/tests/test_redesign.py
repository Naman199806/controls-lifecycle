"""Brief 122: the dark engineering-drawing redesign. Static checks, like test_landing.py.

Header nav, the 50/50 hero, the how-it-works schematic, the six capability cells, the use-case tabs, one look on
every page, free-licence photos with credits, contrast and image weight. Run: pytest apps/landing/tests
"""
from __future__ import annotations

import re

import pytest

from test_landing import SITE, Collector, parse, visible_text

CSS = (SITE / "styles.css").read_text(encoding="utf-8")
JS = (SITE / "main.js").read_text(encoding="utf-8")
INDEX = (SITE / "index.html").read_text(encoding="utf-8")
ALL_PAGES = ["index.html", "pricing.html", "security.html", "testing.html", "about.html", "customers.html", "integrators.html",
             "thanks.html", "404.html", "lookup/index.html", "proof.html", "try.html"]
NAV = ["Product", "Pilot program", "Proof", "Security", "Customers", "About"]


def html(name: str) -> str:
    return (SITE / name).read_text(encoding="utf-8")


def section(page: str, sid: str) -> str:
    return page.split(f'id="{sid}"')[1].split("</section>")[0]


def strip(fragment: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", fragment)).strip()


def collect(fragment: str) -> Collector:
    c = Collector()
    c.feed(fragment)
    return c


# --- one header, one footer, one look on every page --------------------------------------------

@pytest.mark.parametrize("page", ALL_PAGES)
def test_header_has_logo_mark_the_nav_links_and_one_outlined_waitlist_button(page):
    head = html(page).split("<header")[1].split("</header>")[0]
    c = collect("<header" + head)
    assert c.find("svg", **{"class": "logo-mark"}), "square grid logo mark"
    nav = head.split('class="site-nav"')[1].split("</nav>")[0]
    assert [strip(a) for a in re.findall(r"<a [^>]*>(.*?)</a>", nav)] == NAV
    buttons = c.find("a", **{"class": "btn btn-outline btn-sm"})
    assert len(buttons) == 1 and buttons[0]["href"].endswith("#waitlist")
    assert "Join the waitlist" in strip(head)


@pytest.mark.parametrize("page", ALL_PAGES)
def test_every_page_shares_the_footer(page):
    c = parse(page)
    assert c.find("footer", **{"class": "site-footer dark"})
    foot = html(page).split("<footer")[1].split("</footer>")[0]
    for target in ["pricing.html", "security.html", "about.html", "integrators.html", "customers.html"]:
        assert target in foot, target


@pytest.mark.parametrize("page", ["pricing.html", "security.html", "about.html", "customers.html", "integrators.html"])
def test_exactly_one_link_marks_the_current_page(page):
    current = [a.get("href") for t, a in parse(page).tags if t == "a" and a.get("aria-current") == "page"]
    assert current == [page]


def test_nav_is_uppercase_and_focus_is_visible():
    assert re.search(r"\.site-nav a\s*{[^}]*text-transform:\s*uppercase", CSS)
    assert re.search(r"\.btn-outline\s*{[^}]*border:\s*1px solid", CSS)
    assert re.search(r":focus-visible\s*{[^}]*outline:\s*2px solid", CSS)


def test_style_is_charcoal_with_thin_grid_lines_and_no_gradients_or_glow():
    root = CSS.split("--bg:")[1].split(";")[0].strip().lower()
    assert root in {"#1e1e1e", "#1f1f1f", "#202020", "#212121", "#222222", "#232323"}
    assert "--grid: #2e2e2e;" in CSS
    assert "gradient(" not in CSS
    assert "box-shadow" not in CSS.replace("box-shadow: none", "")
    assert "text-shadow" not in CSS


def luminance(hex_color: str) -> float:
    rgb = [int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def token(name: str) -> str:
    return re.search(rf"--{name}:\s*(#[0-9a-fA-F]{{6}});", CSS).group(1)


@pytest.mark.parametrize("fg", ["ink", "muted", "faint", "accent"])
@pytest.mark.parametrize("bg", ["bg", "bg-2", "panel"])
def test_text_colours_meet_4_5_to_1_on_every_surface(fg, bg):
    assert contrast(token(fg), token(bg)) >= 4.5, (fg, bg, round(contrast(token(fg), token(bg)), 2))


# --- hero ---------------------------------------------------------------------------------------

def test_hero_is_a_50_50_split_with_a_photo_that_bleeds_to_the_edge():
    hero = INDEX.split('<section class="hero"')[1].split("</section>")[0]
    c = collect(hero)
    copy = hero.split('class="hero-copy"')[1].split('class="hero-media"')[0]
    assert "<h1" in copy and 'class="lede"' in copy
    assert len(re.findall(r'class="btn [^"]*"', copy)) == 1 and "btn-outline" in copy
    imgs = c.find("img")
    assert len(imgs) == 1
    img = imgs[0]
    assert img.get("loading") != "lazy" and img.get("fetchpriority") == "high"
    assert img["src"].startswith("img/photo-") and img.get("alt")
    assert (SITE / img["src"]).stat().st_size < 250_000
    for part in img["srcset"].split(","):
        assert (SITE / part.split()[0]).stat().st_size < 250_000
    assert re.search(r"\.hero-split\s*{[^}]*grid-template-columns:\s*(1fr 1fr|repeat\(2, minmax\(0, 1fr\)\))", CSS)
    assert re.search(r"\.hero-media img\s*{[^}]*object-fit:\s*cover", CSS)
    assert re.search(r"\.hero-copy\s*{[^}]*border-right:\s*1px solid var\(--grid\)", CSS)


def test_hero_headline_is_large_tight_and_sans():
    rule = re.search(r"\.hero h1\s*{([^}]*)}", CSS).group(1)
    assert "var(--font-sans)" in rule
    size = re.search(r"font-size:\s*clamp\([^,]+,[^,]+,\s*([\d.]+)rem\)", rule).group(1)
    assert 4 <= float(size) <= 4.5  # 64 to 72 px on desktop
    assert float(re.search(r"line-height:\s*([\d.]+)", rule).group(1)) <= 1.05


def test_statement_section_follows_the_hero():
    after = INDEX.split("</section>", 1)[1]
    first = after.split("</section>")[0]
    assert 'class="section statement' in first
    assert "Every stop, solved once." in strip(first)


# --- how it works -------------------------------------------------------------------------------

def test_how_it_works_has_a_checklist_and_a_line_schematic():
    how = section(INDEX, "how")
    items = re.findall(r"<li[^>]*>(.*?)</li>", how.split('class="checklist"')[1].split("</ul>")[0], re.S)
    assert len(items) == 4
    svg = re.search(r'<svg class="schematic"(.*?)</svg>', how, re.S)
    assert svg, "inline SVG schematic"
    body = svg.group(1)
    assert 'role="img"' in body and "aria-labelledby" in body and "<title" in body and "<desc" in body
    labels = [strip(t) for t in re.findall(r"<text[^>]*>(.*?)</text>", body, re.S)]
    for label in ["FAULT", "LINE MAIN", "MANUALS", "PLC", "HISTORY", "FIX + SPARE", "LESSON SAVED"]:
        assert label in labels, label
    order = [labels.index(x) for x in ["FAULT", "LINE MAIN", "FIX + SPARE", "LESSON SAVED"]]
    assert order == sorted(order)
    assert len(re.findall(r"<rect ", body)) >= 4 and ("<path" in body or "<line" in body)
    assert re.search(r"\.schematic text\s*{[^}]*font-family:\s*var\(--font-mono\)", CSS)


# --- what we do ---------------------------------------------------------------------------------

def test_capabilities_are_six_cells_in_a_3_by_2_grid_with_icons():
    caps = section(INDEX, "capabilities")
    cells = re.findall(r'<li class="cap[^"]*".*?</li>', caps, re.S)
    assert len(cells) == 6
    for cell in cells:
        assert '<svg class="icon' in cell and "<h3>" in cell and "<p>" in cell
    assert re.search(r"\.caps\s*{[^}]*grid-template-columns:\s*repeat\(3, minmax\(0, 1fr\)\)", CSS)
    assert re.search(r"\.cap\s*{[^}]*border-(right|bottom):\s*1px solid var\(--grid\)", CSS)


# --- use cases ----------------------------------------------------------------------------------

def test_use_case_tabs_are_a_keyboard_reachable_vertical_tablist():
    who = section(INDEX, "who")
    c = collect(who)
    lists = c.find("div", role="tablist")
    assert len(lists) == 1 and lists[0].get("aria-orientation") == "vertical" and lists[0].get("aria-label")
    tabs = c.find("button", role="tab")
    assert [strip(re.search(rf'id="{t["id"]}"[^>]*>(.*?)</button>', who, re.S).group(1)) for t in tabs] == [
        "Line owners", "Maintenance", "Controls engineers"]
    assert [t.get("aria-selected") for t in tabs] == ["true", "false", "false"]
    assert [t.get("tabindex") for t in tabs] == [None, "-1", "-1"]  # roving tabindex: Tab reaches the active one
    for i, tab in enumerate(tabs):
        panel = c.find("div", id=tab["aria-controls"])
        assert len(panel) == 1 and panel[0]["role"] == "tabpanel" and panel[0]["aria-labelledby"] == tab["id"]
        assert panel[0].get("tabindex") == "0"
        assert ("hidden" in panel[0]) == (i > 0)
    for img in c.find("img"):
        assert img.get("alt") and img.get("loading") == "lazy"


def test_script_drives_every_tablist_with_arrow_keys():
    assert 'querySelectorAll("[role=tablist]")' in JS
    for key in ("ArrowDown", "ArrowUp", "ArrowRight", "ArrowLeft", "Home", "End"):
        assert key in JS, key
    assert "aria-orientation" in JS


def test_active_use_case_tab_is_highlighted():
    assert re.search(r'\.vtab\[aria-selected="true"\]\s*{[^}]*', CSS)


# --- images -------------------------------------------------------------------------------------

def test_images_below_the_fold_are_lazy():
    imgs = parse("index.html").find("img")
    eager = [i["src"] for i in imgs if i.get("loading") != "lazy"]
    assert eager == [next(i["src"] for i in imgs if i["src"].startswith("img/photo-"))]


def test_every_photo_has_a_free_licence_credit():
    credits = (SITE / "img" / "CREDITS.md").read_text(encoding="utf-8")
    photos = sorted(p.name for p in (SITE / "img").glob("photo-*.webp") if not p.stem.endswith("-sm"))
    assert len(photos) >= 3
    for name in photos:
        stem = name.removesuffix(".webp")
        assert (SITE / "img" / f"{stem}-sm.webp").is_file(), stem
        row = next(line for line in credits.splitlines() if f"`{name}`" in line)
        assert re.search(r"https://(unsplash\.com/photos|www\.pexels\.com/photo)/", row), row
        assert "Unsplash License" in row or "Pexels License" in row, row
    for page in ALL_PAGES:
        for t, a in parse(page).tags:
            if t == "img" and "photo-" in a.get("src", ""):
                assert (SITE / a["src"].lstrip("/")).is_file()


def test_photos_are_sized_about_1600_and_800():
    from struct import unpack

    def webp_width(path) -> int:
        data = path.read_bytes()[:30]
        if data[12:16] == b"VP8 ":
            return unpack("<H", data[26:28])[0] & 0x3FFF
        if data[12:16] == b"VP8L":
            return (unpack("<I", data[21:25])[0] & 0x3FFF) + 1
        return int.from_bytes(data[24:27], "little") + 1  # VP8X

    for p in (SITE / "img").glob("photo-*.webp"):
        assert webp_width(p) == (800 if p.stem.endswith("-sm") else 1600), p.name


def test_fonts_stay_self_hosted_and_headings_use_inter():
    assert re.search(r"h1, h2, h3\s*{[^}]*font-family:\s*var\(--font-sans\)", CSS)
    for page in ALL_PAGES:
        assert "fonts.googleapis" not in html(page) and "cdn" not in html(page).lower()


def test_page_copy_is_kept():
    text = visible_text(parse("index.html"))
    for phrase in ["The AI partner for line owners and line engineers", "Read-only, never touches a machine",
                   "Every fact shows its source", "A person approves every change", "One engineer that knows the whole line.",
                   "The same stop comes back because nobody wrote down the fix.", "Built for how plants work.",
                   "Fewer minutes lost to stops, for everyone who keeps the line running.", "Questions"]:
        assert phrase in text, phrase


# --- follow-up: company grid, closing CTA band, four-column footer ------------------------------------

FOOTER_COLUMNS = {
    "Racklore": ["About", "Customers", "Integrators"],
    "Product": ["How it works", "Line main", "OEE and KPIs", "Troubleshooting", "Spares", "How we test"],
    "Use cases": ["Line owners", "Maintenance", "Controls engineers"],
    "Company": ["Security", "Pilot program", "Contact"],
}


def footer_of(page: str) -> str:
    return html(page).split("<footer")[1].split("</footer>")[0]


def test_company_grid_has_four_thin_line_cells():
    company = section(INDEX, "company-info")
    heads = [strip(h) for h in re.findall(r"<h3>(.*?)</h3>", company, re.S)]
    assert heads == ["Mission", "Founder", "Security", "Contact"]
    assert len(re.findall(r'class="card company-cell', company)) == 4
    assert 'id="contact"' in company and 'href="#waitlist"' in company


def test_closing_cta_band_is_a_full_bleed_photo_with_headline_and_one_outlined_button():
    main = INDEX.split('<main id="main">')[1].split("</main>")[0]
    sections = re.findall(r"<section[^>]*>.*?</section>", main, re.S)
    band = sections[-1]
    assert 'class="cta-band"' in band, "the CTA band closes the page"
    c = collect(band)
    imgs = c.find("img")
    assert len(imgs) == 1 and imgs[0].get("loading") == "lazy" and imgs[0].get("alt")
    assert imgs[0]["src"].startswith("img/photo-")
    assert strip(re.search(r"<h2[^>]*>(.*?)</h2>", band, re.S).group(1)) == "Run your line from one place."
    buttons = re.findall(r'<a class="(btn[^"]*)" href="([^"]+)"[^>]*>(.*?)</a>', band, re.S)
    assert [(cls, href, strip(text)) for cls, href, text in buttons] == [("btn btn-outline btn-lg", "#waitlist", "Join the waitlist")]
    # full bleed (not inside .wrap), photo covers it, copy sits bottom-left
    assert not band.split(">", 1)[1].lstrip().startswith('<div class="wrap')
    assert re.search(r"\.cta-band img\s*{[^}]*object-fit:\s*cover", CSS)
    assert re.search(r"\.cta-band\s*{[^}]*align-items:\s*end", CSS)
    assert "gradient(" not in CSS


@pytest.mark.parametrize("page", ALL_PAGES)
def test_footer_has_four_columns_with_the_brief_links_and_a_bottom_row(page):
    foot = footer_of(page)
    cols = re.findall(r'<nav class="footer-col"[^>]*>(.*?)</nav>', foot, re.S)
    assert len(cols) == 4
    for (head, labels), col in zip(FOOTER_COLUMNS.items(), cols):
        assert strip(re.search(r'<p class="footer-head">(.*?)</p>', col, re.S).group(1)) == head
        below = col.split("</p>", 1)[1]  # the heading may itself be the logo link
        links = [strip(a) for a in re.findall(r"<a [^>]*>(.*?)</a>", below, re.S)]
        assert links == list(labels), (page, head)
    bottom = foot.split('class="footer-bottom"')[1]
    assert "© 2026 Racklore" in strip(bottom)
    assert [strip(a) for a in re.findall(r"<a [^>]*>(.*?)</a>", bottom, re.S)] == ["Privacy", "Terms"]


def test_footer_columns_are_divided_by_thin_vertical_lines():
    assert re.search(r"\.footer-col \+ \.footer-col\s*{[^}]*border-left:\s*1px solid var\(--grid\)", CSS)
    assert re.search(r"\.footer-bottom\s*{[^}]*justify-content:\s*space-between", CSS)


def test_footer_anchors_exist_on_the_home_page():
    for page in ALL_PAGES:
        for href in re.findall(r'href="([^"]+)"', footer_of(page)):
            path, _, frag = href.partition("#")
            target = path.lstrip("/") or "index.html"
            if not frag or target.startswith("http"):
                continue
            assert f'id="{frag}"' in html(target), (page, href)


def test_use_case_links_select_their_tab():
    assert "hashchange" in JS and 'getAttribute("role") !== "tab"' in JS


# --- brief 132: Customers and About are linked the same way everywhere ---------------------------

@pytest.mark.parametrize("page", ALL_PAGES)
def test_nav_and_footer_both_link_customers_and_about(page):
    text = html(page)
    head = text.split("<header")[1].split("</header>")[0]
    foot = text.split("<footer")[1].split("</footer>")[0]
    for part in (head, foot):
        for target in ("about.html", "customers.html"):
            assert re.search(rf'href="/?{re.escape(target)}"', part), (page, target)


def test_customers_loader_script_is_only_on_the_customers_page():
    for page in ALL_PAGES:
        if page != "customers.html":
            assert "customers.js" not in html(page), page
    if "customers.js" in html("customers.html"):
        assert (SITE / "customers.js").exists()
