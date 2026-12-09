/*
 * racklore.ai landing page behaviour. Progressive enhancement only: with this file blocked the page
 * still reads top to bottom, the hero preview shows its final static state and the form still posts.
 * No trackers, no network requests.
 */
(function () {
  "use strict";

  var doc = document.documentElement;
  doc.classList.add("js");
  var reduceQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
  var hasIO = "IntersectionObserver" in window;

  /* ---- Sticky header: solid once the page scrolls ------------------------------------------ */
  var header = document.querySelector(".site-header");
  var sentinel = document.querySelector(".nav-sentinel");
  if (header && sentinel && hasIO) {
    new IntersectionObserver(function (entries) {
      header.classList.toggle("is-solid", !entries[0].isIntersecting);
    }).observe(sentinel);
  }

  /* ---- Integrator referral: ?ref=CODE fills the waitlist's hidden referral field (brief 115) -- */
  var ref = new URLSearchParams(window.location.search).get("ref");
  if (ref && /^[A-Za-z0-9-]{3,40}$/.test(ref)) {
    document.querySelectorAll('input[name="referral"]').forEach(function (el) { el.value = ref; });
  }

  /* ---- Section reveal on scroll ------------------------------------------------------------ */
  var reveals = document.querySelectorAll(".reveal");
  if (!hasIO || reduceQuery.matches) {
    reveals.forEach(function (el) { el.classList.add("is-in"); });
  } else {
    var revealer = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          entry.target.classList.add("is-in");
          revealer.unobserve(entry.target);
        }
      });
    }, { rootMargin: "0px 0px -6% 0px", threshold: 0.08 });
    reveals.forEach(function (el) { revealer.observe(el); });
  }

  /* ---- Tabs: product tour (horizontal) and use cases (vertical). WAI-ARIA tabs, automatic
   * activation, roving tabindex: Tab reaches the selected tab, arrow keys move between tabs. ---- */
  document.querySelectorAll("[role=tablist]").forEach(function (tablist) {
    var tabs = Array.prototype.slice.call(tablist.querySelectorAll("[role=tab]"));
    var vertical = tablist.getAttribute("aria-orientation") === "vertical";
    var select = function (tab, focus) {
      tabs.forEach(function (t) {
        var on = t === tab;
        t.setAttribute("aria-selected", on ? "true" : "false");
        t.tabIndex = on ? 0 : -1;
        document.getElementById(t.getAttribute("aria-controls")).hidden = !on;
      });
      if (focus) tab.focus();
      if (!vertical) tab.scrollIntoView({ block: "nearest", inline: "nearest" });
    };
    tabs.forEach(function (tab) {
      tab.addEventListener("click", function () { select(tab, false); });
    });
    tablist.addEventListener("keydown", function (e) {
      var i = tabs.indexOf(document.activeElement);
      if (i < 0) return;
      var keys = vertical
        ? { ArrowDown: i + 1, ArrowUp: i - 1, ArrowRight: i + 1, ArrowLeft: i - 1 }
        : { ArrowRight: i + 1, ArrowLeft: i - 1 };
      keys.Home = 0;
      keys.End = tabs.length - 1;
      var next = keys[e.key];
      if (next === undefined) return;
      e.preventDefault();
      select(tabs[(next + tabs.length) % tabs.length], true);
    });
    tablist._select = select;
  });

  /* A link to a tab (the footer's use-case links, e.g. #uc-tab-maint) selects that tab. */
  var openTabFromHash = function () {
    var target = window.location.hash && document.getElementById(window.location.hash.slice(1));
    if (!target || target.getAttribute("role") !== "tab") return;
    var list = target.closest("[role=tablist]");
    if (list && list._select) list._select(target, false);
  };
  window.addEventListener("hashchange", openTabFromHash);
  openTabFromHash();

  /* ---- Waitlist form: show that the submit is in progress ---------------------------------- */
  var form = document.querySelector("form[name=waitlist]");
  if (form) {
    form.addEventListener("submit", function () {
      var button = form.querySelector("button[type=submit]");
      button.setAttribute("aria-busy", "true");
      button.textContent = "Sending";
    });
  }

  /* ---- Hero console: three scenes on one loop ----------------------------------------------
   * Scene "rack": scan the chassis, light the modules, tick in the risk list.
   * Scene "assets": read a plant asset list and give each machine its status pill.
   * Scene "kpi": rank a line's downtime causes (Pareto), then propose a fix for the top one with
   * its cost and payback (an AI suggestion that needs review; the payback is fixed arithmetic).
   * The static HTML is the final state of all three; the scene buttons switch by hand (also when paused
   * or under reduced motion, where nothing moves on its own). */
  var consoleEl = document.querySelector(".console");
  if (!consoleEl) return;
  var chassis = consoleEl.querySelector(".chassis");
  var scanline = consoleEl.querySelector(".scanline");
  var slots = Array.prototype.slice.call(consoleEl.querySelectorAll(".slot:not(.slot-empty)"));
  var rows = Array.prototype.slice.call(consoleEl.querySelectorAll(".risk-row"));
  var scoreNum = consoleEl.querySelector(".score-num");
  var scoreFill = consoleEl.querySelector(".score-fill");
  var scanLabel = consoleEl.querySelector(".scan-label");
  var assetRows = Array.prototype.slice.call(consoleEl.querySelectorAll(".asset-row"));
  var assetSummary = consoleEl.querySelector(".asset-summary");
  var assetLabel = consoleEl.querySelector(".asset-label");
  var pareto = consoleEl.querySelector(".pareto");
  var paretoRows = Array.prototype.slice.call(consoleEl.querySelectorAll(".pareto-row"));
  var fixCard = consoleEl.querySelector(".fix");
  var sceneSwitch = consoleEl.querySelector(".scene-switch");
  var sceneButtons = Array.prototype.slice.call(sceneSwitch.querySelectorAll("button[data-scene]"));
  var toggle = consoleEl.querySelector(".console-toggle");
  var toggleLabel = toggle.querySelector(".sr-only");

  var SCORE = 79;
  // Scene "rack" runs from 0 to SCENE_B, "assets" from SCENE_B to SCENE_C, "kpi" from SCENE_C to CYCLE (ms).
  var SCENE_B = 7600;
  var SCENE_C = 15200;
  var CYCLE = 22800;
  var SCAN_START = 500;
  var SCAN_END = 2900;
  var ROWS_AT = [3000, 3450, 3900];
  var COUNT_START = 3000;
  var COUNT_END = 4500;
  var PILLS_AT = [900, 1400, 1900, 2400, 2900];  // after SCENE_B
  var CHECK_FROM = 400;
  var SUMMARY_AT = 3400;
  var BARS_AT = [400, 750, 1100, 1450, 1800];  // after SCENE_C
  var RANKED_AT = 2400;
  var FIX_AT = 3000;
  var SCENES = { rack: [0, SCENE_B], assets: [SCENE_B, SCENE_C], kpi: [SCENE_C, CYCLE] };

  var elapsed = 0, last = 0, raf = 0;
  var visible = false, paused = false;
  var slotCenters = [], chassisWidth = 0;
  var shown = { slots: -1, rows: -1, score: -1, scanning: null, scene: null, pills: -1, current: -2, summary: null, bars: -1, ranked: null, fix: null };

  function measure() {
    chassisWidth = chassis.clientWidth;
    slotCenters = slots.map(function (s) { return s.offsetLeft + s.offsetWidth / 2; });
  }

  function easeOut(x) { return 1 - Math.pow(1 - x, 3); }

  function renderRack(t) {
    var scanning = t >= SCAN_START && t < SCAN_END;
    var x = scanning ? ((t - SCAN_START) / (SCAN_END - SCAN_START)) * chassisWidth : (t >= SCAN_END ? chassisWidth : 0);
    if (scanning) scanline.style.transform = "translateX(" + x.toFixed(1) + "px)";

    var lit = 0;
    if (t >= SCAN_END) lit = slots.length;
    else if (scanning) while (lit < slots.length && slotCenters[lit] <= x) lit++;
    if (lit !== shown.slots) {
      slots.forEach(function (s, i) { s.classList.toggle("is-on", i < lit); });
      shown.slots = lit;
    }

    if (scanning !== shown.scanning) {
      consoleEl.classList.toggle("is-scanning", scanning);
      scanLabel.textContent = t < SCAN_END ? "Scanning" : "Scan complete";
      shown.scanning = scanning;
    }

    var nRows = ROWS_AT.filter(function (at) { return t >= at; }).length;
    if (nRows !== shown.rows) {
      rows.forEach(function (r, i) { r.classList.toggle("is-hidden", i >= nRows); });
      shown.rows = nRows;
    }

    var p = t <= COUNT_START ? 0 : t >= COUNT_END ? 1 : easeOut((t - COUNT_START) / (COUNT_END - COUNT_START));
    var score = Math.round(SCORE * p);
    if (score !== shown.score) {
      scoreNum.textContent = String(score);
      scoreFill.style.transform = "scaleX(" + (score / 100).toFixed(3) + ")";
      shown.score = score;
    }
  }

  // tb: ms into the assets scene (negative means it has not started: every pill pending).
  function renderAssets(tb) {
    var pills = PILLS_AT.filter(function (at) { return tb >= at; }).length;
    var current = tb >= CHECK_FROM && pills < assetRows.length ? pills : -1;
    if (pills !== shown.pills || current !== shown.current) {
      assetRows.forEach(function (r, i) {
        r.classList.toggle("is-pending", i >= pills);
        r.classList.toggle("is-current", i === current);
      });
      assetLabel.textContent = pills < assetRows.length ? "Reading the list" : "5 machines read";
      shown.pills = pills;
      shown.current = current;
    }
    var summary = tb >= SUMMARY_AT;
    if (summary !== shown.summary) {
      assetSummary.classList.toggle("is-pending", !summary);
      shown.summary = summary;
    }
  }

  // tk: ms into the kpi scene (negative means it has not started: bars empty, no fix shown).
  function renderKpi(tk) {
    var bars = BARS_AT.filter(function (at) { return tk >= at; }).length;
    if (bars !== shown.bars) {
      paretoRows.forEach(function (r, i) { r.classList.toggle("is-pending", i >= bars); });
      shown.bars = bars;
    }
    var ranked = tk >= RANKED_AT;
    if (ranked !== shown.ranked) {
      pareto.classList.toggle("is-ranking", !ranked);
      shown.ranked = ranked;
    }
    var fix = tk >= FIX_AT;
    if (fix !== shown.fix) {
      fixCard.classList.toggle("is-pending", !fix);
      shown.fix = fix;
    }
  }

  function setScene(scene) {
    if (scene === shown.scene) return;
    consoleEl.setAttribute("data-scene", scene);
    sceneButtons.forEach(function (b) {
      b.setAttribute("aria-pressed", b.getAttribute("data-scene") === scene ? "true" : "false");
    });
    shown.scene = scene;
  }

  // Render the state at time t (ms into the cycle). Only touches the DOM when something changes.
  function render(t) {
    if (t < SCENE_B) {
      setScene("rack");
      renderRack(t);
      renderAssets(-1);
      renderKpi(-1);
    } else if (t < SCENE_C) {
      setScene("assets");
      renderRack(SCENE_B - 1);
      renderAssets(t - SCENE_B);
      renderKpi(-1);
    } else {
      setScene("kpi");
      renderRack(SCENE_B - 1);
      renderAssets(SCENE_C - SCENE_B);
      renderKpi(t - SCENE_C);
    }
  }

  function frame(now) {
    elapsed = (elapsed + Math.min(now - last, 64)) % CYCLE;
    last = now;
    render(elapsed);
    raf = requestAnimationFrame(frame);
  }

  function running() { return visible && !paused && !document.hidden && !reduceQuery.matches; }

  function update() {
    if (running() && !raf) {
      measure();
      last = performance.now();
      raf = requestAnimationFrame(frame);
    } else if (!running() && raf) {
      cancelAnimationFrame(raf);
      raf = 0;
    }
  }

  // Show one scene in its final state (reduced motion, or a scene chosen while paused).
  function showFinal(scene) {
    if (raf) { cancelAnimationFrame(raf); raf = 0; }
    measure();
    elapsed = SCENES[scene][1] - 1;
    render(elapsed);
  }

  sceneSwitch.hidden = false;
  sceneButtons.forEach(function (b) {
    b.addEventListener("click", function () {
      var scene = b.getAttribute("data-scene");
      if (running()) {
        elapsed = SCENES[scene][0];
        render(elapsed);
      } else {
        showFinal(scene);
        update();
      }
    });
  });

  var watcher = null;
  function start() {
    toggle.hidden = false;
    elapsed = 0;
    measure();
    render(0);
    if (watcher) {
      update();
    } else if (hasIO) {
      watcher = new IntersectionObserver(function (entries) {
        visible = entries[0].isIntersecting;
        update();
      });
      watcher.observe(consoleEl);
    } else {
      visible = true;
      update();
    }
  }

  toggle.addEventListener("click", function () {
    paused = !paused;
    toggle.setAttribute("aria-pressed", paused ? "true" : "false");
    toggleLabel.textContent = paused ? "Play animation" : "Pause animation";
    update();
  });
  document.addEventListener("visibilitychange", update);
  window.addEventListener("resize", function () { if (raf) measure(); });
  reduceQuery.addEventListener("change", function () {
    if (reduceQuery.matches) { toggle.hidden = true; showFinal(shown.scene || "rack"); } else { start(); }
  });

  if (reduceQuery.matches) showFinal("rack"); else start();
})();
