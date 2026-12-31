/*
 * A line you can touch (brief 387): the sample line in #overview. main.js loads this file and line-demo.css when the
 * section comes near the screen; without them (no script, reduced motion, still loading) the picture stays.
 * The words and the order of the steps are the product's: the stop, its suggested reason, "Last time this happened",
 * the fix, running again. Made-up data, no requests, nothing is stored. One second here is one minute on the line.
 */
(function () {
  "use strict";

  var MACHINES = ["Depalletiser", "Rinser", "Filler", "Capper", "Checker", "Labeller", "Coder", "Case packer", "Palletiser"];
  var FAULTY = 2;
  var CODE = "F21";
  var SUGGESTED = "Jam at infeed";
  var OTHERS = ["Motor tripped", "Sensor fault", "Label roll empty", "Waiting for product"];
  var CAUSE = "Worn star wheel";
  var FIX = "Replaced infeed star wheel and cleared the jam";
  var STOPS_AFTER = 4;   // seconds of running before the fault
  var GAP = 18;          // closest two bottles can stand
  var SPACE = 34;        // distance between bottles as they arrive
  var SPEED = 70;

  /* ---- What happens, without the drawing ------------------------------------------------------------- */
  function start() {
    return { phase: "running", visit: 1, t: 0, stopMin: 0, lost: 0, reason: null, firstFix: 0 };
  }

  function stopped(s) { return s.phase === "stopped" || s.phase === "reason" || s.phase === "fix"; }

  /** Move the clock on; true when the machine has just stopped. */
  function tick(s, dt) {
    s.t += dt;
    if (stopped(s)) { s.stopMin += dt; s.lost += dt; return false; }
    if (s.phase === "done" || s.t < STOPS_AFTER) return false;
    if (s.phase === "again") { s.visit = 2; s.phase = "fix"; } else { s.phase = "stopped"; }
    s.t = 0;
    s.stopMin = 0;
    return true;
  }

  function act(s, what, value) {
    if (what === "open" && s.phase === "stopped") s.phase = "reason";
    else if (what === "confirm" && s.phase === "reason") { s.reason = value; s.phase = "fix"; }
    else if (what === "fixed" && s.phase === "fix") {
      if (s.visit === 1) s.firstFix = Math.max(1, Math.round(s.stopMin));
      s.phase = s.visit === 1 ? "again" : "done";
      s.t = 0;
    } else if (what === "replay") {
      var fresh = start();
      Object.keys(fresh).forEach(function (k) { s[k] = fresh[k]; });
    }
  }

  /** Bottles as distances along the belt. None passes `stopAt` (null: nothing is stopped), none overlaps. */
  function flow(items, dt, stopAt, length) {
    items.sort(function (a, b) { return b - a; });
    var ahead = Infinity;
    for (var i = 0; i < items.length; i++) {
      var x = items[i];
      var limit = ahead - GAP;
      if (stopAt !== null && x <= stopAt) limit = Math.min(limit, stopAt);
      items[i] = ahead = Math.max(x, Math.min(x + SPEED * dt, limit));
    }
    while (items.length && items[0] > length) items.shift();
    if (!items.length || items[items.length - 1] >= SPACE) items.push(0);
  }

  if (typeof module !== "undefined") {
    module.exports = { MACHINES: MACHINES, FAULTY: FAULTY, start: start, stopped: stopped, tick: tick, act: act, flow: flow };
  }
  if (typeof document === "undefined") return;

  /* ---- The drawing and the steps --------------------------------------------------------------------- */
  var figure = document.querySelector("#overview .line-shot");
  if (!figure) return;

  var CELL = 120, ROW = 104, BOX_W = 100, BOX_H = 58;

  function add(parent, tag, attrs, text) {
    var svg = tag === "svg" || (parent && parent.namespaceURI === "http://www.w3.org/2000/svg");
    var el = svg ? document.createElementNS("http://www.w3.org/2000/svg", tag) : document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { el.setAttribute(k, attrs[k]); });
    if (text !== undefined) el.textContent = text;
    if (parent) parent.appendChild(el);
    return el;
  }

  var root = document.createElement("div");
  root.className = "line-demo";
  var bar = add(root, "div", { "class": "ld-bar" });
  add(bar, "p", { "class": "ld-label" }, "Sample line. Made-up data, one second is one minute.");
  var lostLine = add(bar, "p", { "class": "ld-lost" }, "Minutes lost: ");
  var lostNumber = add(lostLine, "strong", {}, "0");
  var pause = add(bar, "button", { type: "button", "class": "btn btn-secondary btn-sm ld-pause" }, "Pause");
  var stage = add(root, "div", { "class": "ld-stage" });
  var status = add(root, "p", { "class": "ld-status", role: "status" });
  var panel = add(root, "div", { "class": "ld-panel" });
  var heading = add(panel, "h3", { tabindex: "-1" });
  var body = add(panel, "div", { "class": "ld-body" });
  figure.parentNode.insertBefore(root, figure);
  figure.hidden = true;

  var state = start(), items = [], boxes = [], dots, track = null, cols = 0, choosing = false;
  var paused = false, onScreen = true, frame = 0, last = 0;

  /* The belt snakes left to right, then right to left: nine across on a desktop, three across on a phone. */
  function draw() {
    var width = stage.clientWidth;
    var next = width >= 940 ? 9 : width >= 560 ? 5 : 3;
    if (next === cols) return;
    cols = next;
    stage.textContent = "";
    boxes = [];
    var rows = Math.ceil(MACHINES.length / cols);
    var svg = add(stage, "svg", { viewBox: "0 0 " + cols * CELL + " " + rows * ROW, role: "group", "aria-label": "Sample line of " + MACHINES.length + " machines" });
    var points = [];
    var places = MACHINES.map(function (_, i) {
      var row = Math.floor(i / cols), col = i % cols;
      if (row % 2) col = cols - 1 - col;
      return { x: col * CELL + CELL / 2, y: row * ROW + 36 };
    });
    var belt = "";
    places.forEach(function (p, i) {
      var from = places[i - 1];
      if (!from) { belt = "M8 " + (p.y + 40); points.push([8, p.y + 40], [p.x, p.y + 40]); belt += "H" + p.x; return; }
      if (from.y === p.y) { belt += "H" + p.x; points.push([p.x, p.y + 40]); return; }
      var edge = from.x > CELL ? cols * CELL - 6 : 6;
      belt += "H" + edge + "V" + (p.y + 40) + "H" + p.x;
      points.push([edge, from.y + 40], [edge, p.y + 40], [p.x, p.y + 40]);
    });
    add(svg, "path", { d: belt, "class": "ld-belt", "aria-hidden": "true" });
    dots = add(svg, "g", { "aria-hidden": "true" });
    places.forEach(function (p, i) {
      var g = add(svg, "g", { "class": "ld-machine" });
      add(g, "rect", { x: p.x - BOX_W / 2, y: p.y - 28, width: BOX_W, height: BOX_H });
      add(g, "path", { d: "M" + p.x + " " + (p.y + 30) + "v10", "aria-hidden": "true" });
      add(g, "text", { x: p.x, y: p.y - 4 }, MACHINES[i]);
      boxes.push({ g: g, note: add(g, "text", { x: p.x, y: p.y + 17, "class": "ld-note" }) });
    });
    var faulty = boxes[FAULTY].g;
    faulty.addEventListener("click", function () { doAct("open"); });
    faulty.addEventListener("keydown", function (e) {
      if (e.key !== "Enter" && e.key !== " ") return;
      e.preventDefault();
      doAct("open");
    });
    var lengths = [0];
    for (var i = 1; i < points.length; i++) {
      lengths.push(lengths[i - 1] + Math.abs(points[i][0] - points[i - 1][0]) + Math.abs(points[i][1] - points[i - 1][1]));
    }
    var at = points.findIndex(function (p) { return p[0] === places[FAULTY].x && p[1] === places[FAULTY].y + 40; });
    track = { points: points, lengths: lengths, length: lengths[lengths.length - 1], stopAt: lengths[at] };
    items = [];
    for (var n = 0; n < 160; n++) flow(items, 0.1, null, track.length);
    if (stopped(state)) { for (var m = 0; m < 160; m++) flow(items, 0.1, track.stopAt, track.length); }
    mark();
    place();
  }

  function place() {
    while (dots.childNodes.length < items.length) add(dots, "rect", { width: 7, height: 7, "class": "ld-dot" });
    while (dots.childNodes.length > items.length) dots.removeChild(dots.lastChild);
    var p = track.points, l = track.lengths;
    items.forEach(function (d, n) {
      var i = 1;
      while (i < l.length - 1 && l[i] < d) i++;
      var f = l[i] === l[i - 1] ? 0 : Math.max(0, Math.min(1, (d - l[i - 1]) / (l[i] - l[i - 1])));
      dots.childNodes[n].setAttribute("x", p[i - 1][0] + (p[i][0] - p[i - 1][0]) * f - 3.5);
      dots.childNodes[n].setAttribute("y", p[i - 1][1] + (p[i][1] - p[i - 1][1]) * f - 3.5);
    });
  }

  /* What each machine says about itself, and whether the stopped one can be opened. */
  function mark() {
    var down = stopped(state);
    boxes.forEach(function (b, i) {
      var word = !down ? "Running" : i === FAULTY ? "Stopped" : i < FAULTY ? "Blocked" : "Waiting";
      b.note.textContent = word;
      b.g.setAttribute("data-state", word.toLowerCase());
    });
    var g = boxes[FAULTY].g, open = state.phase === "stopped";
    var set = { role: "button", tabindex: "0", "aria-label": "Filler, stopped. Open the stop" };
    Object.keys(set).forEach(function (k) { if (open) g.setAttribute(k, set[k]); else g.removeAttribute(k); });
    g.classList.toggle("is-open", open);
  }

  function button(parent, text, action, value, kind) {
    var b = add(parent, "button", { type: "button", "class": "btn " + (kind || "btn-primary") }, text);
    b.addEventListener("click", function () { doAct(action, value); });
    return b;
  }

  function facts(parent, rows) {
    var dl = add(parent, "dl", {});
    rows.forEach(function (row) {
      var div = add(dl, "div", {});
      add(div, "dt", {}, row[0]);
      add(div, "dd", {}, row[1]);
    });
  }

  function lastTime(second) {
    add(body, "p", { "class": "ld-muted" }, "Past fixes for " + CODE + ", written by the people who closed them");
    add(body, "p", { "class": "ld-why" }, "Same machine, same fault code " + CODE);
    facts(body, [
      ["Cause", CAUSE],
      ["What fixed it", FIX],
      ["Time to fix", (second ? state.firstFix : 12) + " min"],
      ["Fixed by", second ? "You, a moment ago" : "A technician on an earlier shift"],
      ["Source", second ? "The ticket you closed a moment ago" : "Ticket #901, closed as fixed (sample)"]
    ]);
  }

  var SAY = {
    running: "The line is running. Watch for a stop.",
    stopped: "The Filler has stopped. Select it on the line, or use the button below.",
    reason: "Say why it stopped.",
    fix: "Reason saved. The fix that worked last time is below.",
    again: "The Filler is running again and the minutes have stopped counting.",
    done: "The Filler is running again."
  };

  function show() {
    var phase = state.phase, second = state.visit === 2;
    status.textContent = second && phase === "fix" ? "The same fault again. The fix is already here." : SAY[phase];
    body.textContent = "";
    if (phase === "running") {
      heading.textContent = "Every machine is running";
      add(body, "p", {}, "In a few seconds one of them stops by itself.");
    } else if (phase === "stopped") {
      heading.textContent = "Stops that need a reason";
      add(body, "p", {}, "Filler, fault " + CODE + ". Still stopped.");
      button(body, "Open the Filler stop", "open");
    } else if (phase === "reason") {
      heading.textContent = "Filler, fault " + CODE + ". Still stopped";
      add(body, "p", { "class": "ld-why" }, "Suggested: " + SUGGESTED + " (fault " + CODE + ")");
      add(body, "p", { "class": "ld-muted" }, "Fault " + CODE + " is mapped to this reason in the plant's fault map. Tap to confirm, or pick another reason.");
      var row = add(body, "div", { "class": "ld-actions" });
      button(row, "Confirm: " + SUGGESTED, "confirm", SUGGESTED);
      var more = add(row, "button", { type: "button", "class": "btn btn-secondary", "aria-expanded": String(choosing) }, "Give a reason");
      var list = add(body, "div", { "class": "ld-actions" });
      list.hidden = !choosing;
      OTHERS.forEach(function (r) { button(list, r, "confirm", r, "btn-secondary"); });
      more.addEventListener("click", function () {
        choosing = !choosing;
        list.hidden = !choosing;
        more.setAttribute("aria-expanded", String(choosing));
      });
    } else if (phase === "fix") {
      heading.textContent = "Last time this happened";
      if (second) add(body, "p", {}, "Filler, fault " + CODE + " again. Suggested reason: " + state.reason + ", as last time.");
      else add(body, "p", {}, state.reason + " saved for Filler.");
      lastTime(second);
      button(add(body, "div", { "class": "ld-actions" }), "Fixed. Save the fix", "fixed");
    } else if (phase === "again") {
      heading.textContent = "Running again";
      add(body, "p", {}, "The fix is saved: " + state.firstFix + " min lost this time. Now watch what happens when the same fault comes back.");
    } else {
      heading.textContent = "Solved once";
      add(body, "p", { "class": "ld-end" }, "Every stop, solved once: the next time it happens, the fix is already on the screen.");
      var end = add(body, "div", { "class": "ld-actions" });
      add(end, "a", { "class": "btn btn-primary", href: "#waitlist" }, "Join the waitlist");
      button(end, "Play it again", "replay", null, "btn-secondary");
    }
  }

  /* Something a person did: the new step gets the focus, so a keyboard or a screen reader goes with it. */
  function doAct(what, value) {
    var before = state.phase;
    act(state, what, value);
    if (state.phase === before) return;
    choosing = false;
    if (what === "replay") lostNumber.textContent = "0";
    mark();
    show();
    heading.focus();
    run();
  }

  function step(now) {
    var dt = last ? Math.min(0.1, (now - last) / 1000) : 0;
    last = now;
    var held = panel.contains(document.activeElement);
    if (tick(state, dt)) {
      mark();
      show();
      if (held) heading.focus({ preventScroll: true });
    }
    lostNumber.textContent = String(Math.floor(state.lost));
    flow(items, dt, stopped(state) ? track.stopAt : null, track.length);
    place();
    frame = requestAnimationFrame(step);
  }

  /* The one place that starts and stops all movement. */
  function run() {
    var go = !paused && onScreen && !document.hidden;
    if (go && !frame) { last = 0; frame = requestAnimationFrame(step); }
    if (!go && frame) { cancelAnimationFrame(frame); frame = 0; }
    root.setAttribute("data-moving", go ? "yes" : "no");
  }

  pause.addEventListener("click", function () {
    paused = !paused;
    pause.textContent = paused ? "Play" : "Pause";
    run();
  });
  document.addEventListener("visibilitychange", run);
  new IntersectionObserver(function (entries) {
    onScreen = entries[entries.length - 1].isIntersecting;
    run();
  }).observe(root);
  window.addEventListener("resize", draw);

  draw();
  show();
  run();
})();
