"""Static checks for the racklore.ai landing page (brief 58).

The site is plain HTML + CSS with no build step, so these tests read the files directly.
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
PAGES = ["index.html", "thanks.html", "404.html"]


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
    for section in ["problem", "how", "trust", "screens", "who", "faq", "waitlist"]:
        assert section in ids, section


def test_hero_promise(index):
    h1 = visible_text(index)
    assert "obsolete" in h1 and "before they fail" in h1


def test_how_it_works_has_three_steps(index):
    text = visible_text(index)
    for step in ["Upload a PLC project", "See the risk", "Plan migrations"]:
        assert step in text


def test_faq_covers_security_air_gap_vendors(index):
    text = visible_text(index).lower()
    assert "air-gapped" in text
    assert "security" in text
    assert "which vendors" in text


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
def test_no_scripts_trackers_or_third_party_requests(page):
    html = (SITE / page).read_text(encoding="utf-8")
    assert "<script" not in html.lower()
    c = parse(page)
    for tag, attrs in c.tags:
        for key in ("src", "href", "srcset"):
            value = attrs.get(key) or ""
            if tag == "a" and key == "href":
                continue  # outbound links are fine, they load nothing
            assert not re.search(r"(https?:)?//", value), (tag, value)


def test_css_loads_nothing_from_other_hosts():
    css = (SITE / "styles.css").read_text(encoding="utf-8")
    assert "@import" not in css
    for url in re.findall(r"url\(([^)]+)\)", css):
        assert "//" not in url, url


def test_inter_is_self_hosted():
    css = (SITE / "styles.css").read_text(encoding="utf-8")
    assert '"Inter Variable"' in css
    src = re.search(r"@font-face\s*{[^}]*url\(\"?([^\")]+)", css).group(1)
    assert (SITE / src).is_file()
    assert (SITE / "fonts" / "OFL.txt").is_file()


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
    assert "script-src 'none'" in csp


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
    for claim in ["customers", "trusted by", "% less", "% fewer", "saved $", "plants use"]:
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
