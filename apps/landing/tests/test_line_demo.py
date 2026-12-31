"""Brief 387: a line you can touch. The sample line in #overview: how it is loaded, what it says, and its order of steps.

The state machine of line-demo.js is run in Node (no DOM needed). Run: pytest apps/landing
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

from test_landing import HYPE, ROOT, SITE, parse

JS = (SITE / "line-demo.js").read_text(encoding="utf-8")
CSS = (SITE / "line-demo.css").read_text(encoding="utf-8")
MAIN = (SITE / "main.js").read_text(encoding="utf-8")
INDEX = (SITE / "index.html").read_text(encoding="utf-8")
OVERVIEW = INDEX.split('id="overview"')[1].split("</section>")[0]


def node(script: str):
    exe = shutil.which("node")
    if not exe:
        pytest.skip("Node is not installed")
    code = f"const d = require({json.dumps(str(SITE / 'line-demo.js'))});\n{script}"
    out = subprocess.run([exe, "-e", code], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


# --- loading -----------------------------------------------------------------------------------------------------

def test_the_picture_stays_in_the_html_for_no_script():
    assert 'class="line-shot' in OVERVIEW and 'src="img/line-3d.webp"' in OVERVIEW
    assert "hidden" not in OVERVIEW.split("<figure")[1].split(">")[0]


def test_nothing_of_the_demo_is_in_the_first_load():
    assert "line-demo" not in INDEX
    assert [s["src"] for s in parse("index.html").find("script")] == ["main.js"]


def test_main_js_loads_it_only_near_the_screen_and_never_with_reduced_motion():
    loader = MAIN.split("A line you can touch")[1].split("/* ----")[0]
    assert "line-demo.js" in loader and "line-demo.css" in loader
    assert "IntersectionObserver" in loader and "rootMargin" in loader
    assert "!reduceQuery.matches" in loader and "hasIO" in loader


def test_our_own_script_is_small_with_no_library_and_no_requests():
    assert (SITE / "line-demo.js").stat().st_size + (SITE / "main.js").stat().st_size <= 25_000
    for banned in ["fetch(", "XMLHttpRequest", "sendBeacon", "WebSocket", "EventSource", "import(", "require(", "localStorage",
                   "document.cookie", "innerHTML", 'setAttribute("style"']:
        assert banned not in JS, banned
    urls = [u for u in re.findall(r"https?://[^\"'\s)]+", JS + CSS) if u != "http://www.w3.org/2000/svg"]
    assert urls == []


def test_look_of_brief_122():
    assert "gradient(" not in CSS and "box-shadow" not in CSS and "text-shadow" not in CSS
    assert "border-radius" not in CSS


# --- behaviour that only the browser can do: the code must ask for it ----------------------------------------------

def test_nothing_moves_off_screen_in_a_hidden_tab_or_when_paused():
    assert "visibilitychange" in JS and "document.hidden" in JS
    assert "IntersectionObserver" in JS and "cancelAnimationFrame" in JS
    assert '"Pause"' in JS and '"Play"' in JS


def test_each_step_is_text_for_a_screen_reader_and_reachable_by_keyboard():
    assert '"role", "status"' in JS or 'role: "status"' in JS
    assert 'role: "button"' in JS and "Enter" in JS and "tabindex" in JS
    assert ":focus-visible" in CSS


def test_the_sample_says_so_and_ends_on_one_sentence_and_the_waitlist():
    assert "Sample line. Made-up data" in JS
    assert "Every stop, solved once" in JS and '"Join the waitlist"' in JS and '"#waitlist"' in JS


def test_copy_has_no_hype_words_or_exclamation_marks():
    copy = " ".join(re.findall(r'"([^"\n]*)"', JS)).lower()
    for word in HYPE:
        assert not re.search(rf"\b{re.escape(word)}\b", copy), word
    assert "!" not in copy


def test_the_words_are_the_products_own():
    """The product wins: if it renames one of these, the site has to follow."""
    web = ROOT / "apps/web"
    product = (web / "messages/en.json").read_text(encoding="utf-8") + "".join(
        (web / f"features/fault-history/{n}").read_text(encoding="utf-8") for n in ["last-time-panel.tsx", "close-with-fix.tsx", "logic.ts"])
    for words in ["Stops that need a reason", "Give a reason", "Confirm: ", "Tap to confirm, or pick another reason.", "Still stopped",
                  "Last time this happened", "written by the people who closed them", "What fixed it", "Save the fix",
                  "Same machine, same fault code", "Time to fix", "Fixed by", "Cause"]:
        assert words in product, f"the product no longer says {words!r}"
        assert words in JS, words


# --- the order of the steps ----------------------------------------------------------------------------------------

def test_stop_reason_fix_running_then_the_same_fault_shows_the_fix_at_once():
    seen = node("""
      const s = d.start(), seen = [];
      const note = () => seen.push([s.phase, s.visit, d.stopped(s), Math.floor(s.lost)]);
      const run = (sec) => { for (let i = 0; i < sec * 10; i++) d.tick(s, 0.1); };
      note(); run(6); note(); run(5); note();
      d.act(s, "open"); note();
      d.act(s, "confirm", "Jam at infeed"); note();
      run(2); d.act(s, "fixed"); note();
      const lost = s.lost; run(2); const same = s.lost === lost;
      run(6); note(); d.act(s, "fixed"); note(); run(60); note();
      console.log(JSON.stringify({seen, same, reason: s.reason, firstFix: s.firstFix}));
    """)
    phases = [(p, v, down) for p, v, down, _ in seen["seen"]]
    assert phases == [("running", 1, False), ("stopped", 1, True), ("stopped", 1, True), ("reason", 1, True), ("fix", 1, True),
                      ("again", 1, False), ("fix", 2, True), ("done", 2, False), ("done", 2, False)]
    lost = [n for *_, n in seen["seen"]]
    assert lost[0] == 0 and 0 < lost[1] < lost[2], "minutes count while the machine is stopped"
    assert seen["same"], "and stop counting once it runs"
    assert lost[-1] == lost[-2]
    assert seen["reason"] == "Jam at infeed" and seen["firstFix"] >= 1


def test_a_step_cannot_be_skipped_and_replay_starts_over():
    out = node("""
      const s = d.start();
      for (const a of ["open", "confirm", "fixed"]) d.act(s, a);
      const early = s.phase;
      for (let i = 0; i < 100; i++) d.tick(s, 0.1);
      d.act(s, "fixed"); const skipped = s.phase;
      d.act(s, "replay");
      console.log(JSON.stringify({early, skipped, after: [s.phase, s.visit, s.lost]}));
    """)
    assert out == {"early": "running", "skipped": "stopped", "after": ["running", 1, 0]}


def test_the_line_has_8_to_10_machines_and_product_queues_behind_the_stop():
    out = node("""
      const n = d.MACHINES.length, stopAt = 250, items = [];
      for (let i = 0; i < 600; i++) d.flow(items, 0.05, stopAt, 1000);
      const behind = items.filter((x) => x <= stopAt).sort((a, b) => b - a);
      console.log(JSON.stringify({n, name: d.MACHINES[d.FAULTY], behind, past: items.filter((x) => x > stopAt).length}));
    """)
    assert 8 <= out["n"] <= 10 and out["name"] == "Filler"
    assert out["past"] == 0, "nothing downstream is left once the line has drained"
    assert abs(out["behind"][0] - 250) < 0.01 and len(out["behind"]) > 3
    assert all(a - b >= 17.9 for a, b in zip(out["behind"], out["behind"][1:]))
