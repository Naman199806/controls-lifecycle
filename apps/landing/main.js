/*
 * racklore.ai landing page behaviour. Progressive enhancement only: with this file blocked the page
 * still reads top to bottom and the form still posts.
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

  /* ---- A line you can touch (brief 387): its own script and style, fetched only when #overview is near. Without
   * them (no script, reduced motion, still loading) the picture stays. ---------------------------------- */
  var overview = document.getElementById("overview");
  if (overview && hasIO && !reduceQuery.matches) {
    var near = new IntersectionObserver(function (entries) {
      if (!entries.some(function (entry) { return entry.isIntersecting; })) return;
      near.disconnect();
      var css = document.createElement("link");
      css.rel = "stylesheet";
      css.href = "line-demo.css";
      css.onload = function () {
        var js = document.createElement("script");
        js.src = "line-demo.js";
        document.head.appendChild(js);
      };
      document.head.appendChild(css);
    }, { rootMargin: "300px 0px" });
    near.observe(overview);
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

  /* ---- The phone menu closes once a link in it is followed (it opens without this file) ------ */
  var menu = document.querySelector("details.menu");
  if (menu) menu.addEventListener("click", function (e) { if (e.target.closest("a")) menu.open = false; });

  /* ---- Waitlist form: a wrong field is named in words next to it; a good one shows it is sending. Without this
   * file the browser's own messages do the same job. ----------------------------------------------- */
  var form = document.querySelector("form[name=waitlist]");
  if (form) {
    var words = { name: "Enter your name.", email: "Enter your work email.", company: "Enter your plant or company." };
    var fields = Object.keys(words).map(function (id) { return document.getElementById(id); });
    var check = function (input) {
      var bad = !input.validity.valid || !input.value.trim();
      var note = document.getElementById(input.id + "-error");
      if (bad && !note) {
        note = document.createElement("p");
        note.className = "error";
        note.id = input.id + "-error";
        input.parentNode.appendChild(note);
      }
      if (bad) {
        note.textContent = input.value.trim() ? "Enter an email address like name@company.com." : words[input.id];
        input.setAttribute("aria-invalid", "true");
        input.setAttribute("aria-describedby", note.id);
      } else {
        if (note) note.remove();
        input.removeAttribute("aria-invalid");
        input.removeAttribute("aria-describedby");
      }
      return !bad;
    };
    fields.forEach(function (input) {
      input.addEventListener("input", function () { if (input.getAttribute("aria-invalid")) check(input); });
    });
    form.noValidate = true;
    form.addEventListener("submit", function (e) {
      var wrong = fields.filter(function (input) { return !check(input); });
      if (wrong.length) {
        e.preventDefault();
        wrong[0].focus();
        return;
      }
      var button = form.querySelector("button[type=submit]");
      button.setAttribute("aria-busy", "true");
      button.textContent = "Sending";
    });
  }
})();
