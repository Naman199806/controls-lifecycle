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

  /* ---- Product tour tabs (WAI-ARIA tabs, automatic activation) ----------------------------- */
  var tablist = document.querySelector("[role=tablist]");
  if (tablist) {
    var tabs = Array.prototype.slice.call(tablist.querySelectorAll("[role=tab]"));
    var select = function (tab, focus) {
      tabs.forEach(function (t) {
        var on = t === tab;
        t.setAttribute("aria-selected", on ? "true" : "false");
        t.tabIndex = on ? 0 : -1;
        document.getElementById(t.getAttribute("aria-controls")).hidden = !on;
      });
      if (focus) tab.focus();
      tab.scrollIntoView({ block: "nearest", inline: "nearest" });
    };
    tabs.forEach(function (tab) {
      tab.addEventListener("click", function () { select(tab, false); });
    });
    tablist.addEventListener("keydown", function (e) {
      var i = tabs.indexOf(document.activeElement);
      if (i < 0) return;
      var next = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key];
      if (next === undefined) return;
      e.preventDefault();
      select(tabs[(next + tabs.length) % tabs.length], true);
    });
  }

  /* ---- Waitlist form: show that the submit is in progress ---------------------------------- */
  var form = document.querySelector("form[name=waitlist]");
  if (form) {
    form.addEventListener("submit", function () {
      var button = form.querySelector("button[type=submit]");
      button.setAttribute("aria-busy", "true");
      button.textContent = "Sending";
    });
  }

  /* ---- Hero console: scan the rack, light the modules, tick in the risk list ---------------- */
  var consoleEl = document.querySelector(".console");
  if (!consoleEl) return;
  var chassis = consoleEl.querySelector(".chassis");
  var scanline = consoleEl.querySelector(".scanline");
  var slots = Array.prototype.slice.call(consoleEl.querySelectorAll(".slot:not(.slot-empty)"));
  var rows = Array.prototype.slice.call(consoleEl.querySelectorAll(".risk-row"));
  var scoreNum = consoleEl.querySelector(".score-num");
  var scoreFill = consoleEl.querySelector(".score-fill");
  var scanLabel = consoleEl.querySelector(".scan-label");
  var toggle = consoleEl.querySelector(".console-toggle");
  var toggleLabel = toggle.querySelector(".sr-only");

  var SCORE = 79;
  var CYCLE = 11000;      // one full loop, ms
  var SCAN_START = 500;
  var SCAN_END = 2900;
  var ROWS_AT = [3000, 3450, 3900];
  var COUNT_START = 3000;
  var COUNT_END = 4500;

  var elapsed = 0, last = 0, raf = 0;
  var visible = false, paused = false;
  var slotCenters = [], chassisWidth = 0;
  var shown = { slots: -1, rows: -1, score: -1, scanning: null };

  function measure() {
    chassisWidth = chassis.clientWidth;
    slotCenters = slots.map(function (s) { return s.offsetLeft + s.offsetWidth / 2; });
  }

  function easeOut(x) { return 1 - Math.pow(1 - x, 3); }

  // Render the state at time t (ms into the cycle). Only touches the DOM when something changes.
  function render(t) {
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

  function showFinal() {
    if (raf) { cancelAnimationFrame(raf); raf = 0; }
    measure();
    render(CYCLE - 1);
  }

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
    if (reduceQuery.matches) { toggle.hidden = true; showFinal(); } else { start(); }
  });

  if (!reduceQuery.matches) start();
})();
