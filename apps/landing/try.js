/*
 * "Your own stop log" (brief 388). Everything runs in this browser: no request, no cookie, no storage. The reader
 * and the formulas are the app's own (try-core.js, built from apps/web/features/try/stop-log.ts). This file only
 * helps read a messy file, asks those formulas again for the second and third cause and the longest stop, and
 * draws the page with textContent (never HTML strings): nothing from the file is ever run.
 */
var RackloreTry = (function () {
  "use strict";
  var core = typeof RackloreStopLog !== "undefined" ? RackloreStopLog : require("./try-core.js");
  var MIN_STOPS = 10;

  // ---------- the made-up sample ----------
  var SAMPLE = (function () {
    var plan = [
      ["02", "06:12", "06:31", "Filler 1", "Bowl level low"], ["02", "08:40", "08:48", "Capper 2", "Cap chute jam"],
      ["02", "11:05", "11:52", "Palletizer", "Wrap film broke"], ["02", "14:20", "14:34", "Filler 1", "Bowl level low"],
      ["02", "23:48", "+00:14", "Labeler", "Label reel empty"], ["03", "07:02", "07:13", "Capper 2", "Cap chute jam"],
      ["03", "09:30", "09:55", "Filler 1", "Bowl level low"], ["03", "10:15", "", "Labeler", "Label reel empty"],
      ["03", "13:00", "13:36", "Palletizer", "Wrap film broke"], ["03", "16:44", "16:50", "Capper 2", "Cap chute jam"],
      ["04", "05:58", "06:21", "Filler 1", "Bowl level low"], ["04", "05:58", "06:21", "Filler 1", "Bowl level low"],
      ["04", "12:10", "12:19", "Labeler", "Label sensor dirty"], ["04", "18:05", "18:12", "Capper 2", "Cap chute jam"],
      ["05", "08:00", "08:41", "Palletizer", "Wrap film broke"], ["05", "15:25", "15:40", "Filler 1", "Bowl level low"]
    ];
    var lines = ["Made-up sample stop log: no real plant,,,,", "Machine,Stop start,Stop end,Reason,Fault code"];
    plan.forEach(function (p) {
      var next = p[2].charAt(0) === "+";
      var day = next ? String(Number(p[0]) + 1).padStart(2, "0") : p[0];
      var end = p[2] ? "2026-11-" + day + " " + p[2].replace("+", "") : "";
      lines.push([p[3], "2026-11-" + p[0] + " " + p[1], end, p[4], ""].join(","));
    });
    return lines.join("\n");
  })();

  // ---------- reading a messy file ----------

  /** Which of the two date orders the file's own dates allow. */
  function detectOrder(rows, headerRow, map) {
    var day = false, month = false, either = false, i, j, cols = [map.start, map.end];
    for (i = headerRow + 1; i < rows.length; i++) {
      for (j = 0; j < cols.length; j++) {
        if (cols[j] === undefined) continue;
        var m = String(rows[i][cols[j]] || "").trim().match(/^(\d{1,2})[/.\-](\d{1,2})[/.\-]\d{2,4}/);
        if (!m) continue;
        if (+m[1] > 12) day = true;
        else if (+m[2] > 12) month = true;
        else either = true;
      }
    }
    if (day && month) return { order: "month_first", sure: false, why: "The dates fit neither order everywhere. Check the rows left out." };
    if (day) return { order: "day_first", sure: true, why: "Some dates only work with the day first." };
    if (month) return { order: "month_first", sure: true, why: "Some dates only work with the month first." };
    if (either) return { order: "month_first", sure: false, why: "Every date could be read either way. Read as month first: change it if that is wrong." };
    return { order: "month_first", sure: true, why: "" };
  }

  /** "12,5" minutes is twelve and a half: written with a dot before the reader sees it. "1,250" is left alone. */
  function commaDecimals(rows, headerRow, map) {
    var col = map.duration, changed = 0;
    if (col === undefined) return { rows: rows, changed: 0 };
    var out = rows.map(function (r, i) {
      var v = String(r[col] || "");
      if (i <= headerRow || !/\d,\d{1,2}(?!\d)/.test(v)) return r;
      var copy = r.slice();
      copy[col] = v.replace(/(\d),(\d{1,2})(?!\d)/g, "$1.$2");
      changed++;
      return copy;
    });
    return { rows: out, changed: changed };
  }

  // ---------- the numbers ----------

  function cell(r, map, field) { return map[field] === undefined ? "" : String(r[map[field]] || "").trim(); }
  function machineOf(r, map) { return cell(r, map, "machine") || "(no machine)"; }
  function reasonOf(r, map) { return cell(r, map, "reason") || cell(r, map, "code") || "(no reason)"; }
  function groupOf(machine, reason) { return JSON.stringify([machine.toLowerCase(), reason.toLowerCase()]); }

  /** The app's biggest repeat loss, then the biggest of what is left, twice more. */
  function topCauses(rows, headerRow, map, order) {
    var work = rows, out = [];
    while (out.length < 3) {
      var big = core.analyze(work, headerRow, map, order).biggest;
      if (!big) break;
      out.push(big);
      var key = groupOf(big.machine, big.reason);
      work = work.map(function (r, i) {
        return i > headerRow && groupOf(machineOf(r, map), reasonOf(r, map)) === key ? [] : r;  // blank rows are not rows
      });
    }
    return out;
  }

  /** Each counted row asked on its own, so its minutes are the app's minutes. */
  function longestStop(rows, headerRow, map, order, skipped) {
    var out = {}, best = null;
    skipped.forEach(function (s) { out[s.row] = true; });
    for (var i = headerRow + 1; i < rows.length; i++) {
      if (out[i + 1]) continue;
      var one = core.analyze([rows[headerRow], rows[i]], 0, map, order);
      if (one.stops && (!best || one.totalMinutes > best.minutes)) {
        best = { row: i + 1, minutes: one.totalMinutes, date: one.baseline.from,
                 machine: machineOf(rows[i], map), reason: reasonOf(rows[i], map) };
      }
    }
    return best;
  }

  /** The result, or the plain reason there is none. */
  function summarize(rows, headerRow, map, order) {
    var none = { result: null, causes: [], longest: null, commas: 0 };
    if (!core.mappingReady(map)) {
      none.problem = { kind: "columns", text: "Choose which column holds the stop start, and either the stop end or a duration. Without times there are no minutes to count." };
      return none;
    }
    var read = commaDecimals(rows, headerRow, map);
    var result = core.analyze(read.rows, headerRow, map, order);
    none.result = result;
    none.commas = read.changed;
    if (result.stops === 0) {
      none.problem = { kind: "times", text: "No stop could be read. Each stop needs a start date and time, and an end time or a duration. Check the columns, and see below why each row was left out." };
      return none;
    }
    if (result.stops < MIN_STOPS) {
      none.problem = { kind: "few", text: "Only " + result.stops + (result.stops === 1 ? " stop" : " stops") + " could be read. This needs at least " + MIN_STOPS + " to say anything about what repeats. Use a longer stretch of the log." };
      return none;
    }
    return { problem: null, result: result, commas: read.changed,
             causes: topCauses(read.rows, headerRow, map, order),
             longest: longestStop(read.rows, headerRow, map, order, result.skipped) };
  }

  return { core: core, SAMPLE: SAMPLE, MIN_STOPS: MIN_STOPS, detectOrder: detectOrder,
           commaDecimals: commaDecimals, summarize: summarize };
})();

if (typeof module !== "undefined" && module.exports) module.exports = RackloreTry;

(function () {
  "use strict";
  if (typeof document === "undefined") return;
  var T = RackloreTry, core = T.core;
  var state = { rows: null, headerRow: 0, map: {}, order: null, sample: false, turn: 0 };

  function $(id) { return document.getElementById(id); }
  function set(id, text) { $(id).textContent = text; }
  function show(id, on) { $(id).hidden = !on; }
  function el(tag, text, className) {
    var e = document.createElement(tag);
    if (text !== undefined) e.textContent = text;
    if (className) e.className = className;
    return e;
  }
  function fill(id, children) {
    var box = $(id);
    while (box.firstChild) box.removeChild(box.firstChild);
    children.forEach(function (c) { box.appendChild(c); });
  }
  function short(s, n) { s = String(s); return s.length > n ? s.slice(0, n - 1) + "…" : s; }
  function n(v) { return v.toLocaleString("en-US", { maximumFractionDigits: 1 }); }
  function colName(headers, i) { return short(String(headers[i] || "").trim() || "Column " + (i + 1), 40); }
  function row(tag, cells) {
    var tr = el("tr");
    cells.forEach(function (c) { tr.appendChild(el(tag, c)); });
    return tr;
  }

  function load(rows, sample) {
    state.rows = rows;
    state.sample = sample;
    state.order = null;
    useHeader(core.findHeader(rows));
  }

  function useHeader(h) {
    state.headerRow = h;
    state.map = core.autoMap(state.rows[h] || []);
    drawColumns();
    draw();
  }

  function drawColumns() {
    var headers = state.rows[state.headerRow] || [];
    core.FIELDS.forEach(function (f) {
      var select = $("col-" + f.key);
      var options = [new Option("Not in my file", "")];
      for (var i = 0; i < headers.length; i++) options.push(new Option(colName(headers, i), String(i)));
      fill(select.id, options);
      select.value = state.map[f.key] === undefined ? "" : String(state.map[f.key]);
    });
    $("try-header-row").value = state.headerRow + 1;
    var sample = state.rows.slice(state.headerRow + 1, state.headerRow + 4);
    var head = el("thead"), body = el("tbody");
    head.appendChild(row("th", Array.from(headers, function (_, i) { return colName(headers, i); })));
    sample.forEach(function (r) {
      body.appendChild(row("td", Array.from(headers, function (_, i) { return short(r[i] || "", 40); })));
    });
    fill("try-preview", [head, body]);
    show("try-columns", true);
  }

  function reasonKind(reason) { return reason.replace(/ ".*" /, " ").replace(/row \d+$/, "an earlier row"); }

  function drawSkipped(skipped) {
    var kinds = new Map();
    skipped.forEach(function (s) {
      var k = reasonKind(s.reason);
      if (!kinds.has(k)) kinds.set(k, []);
      kinds.get(k).push(s.row);
    });
    var items = Array.from(kinds, function (e) {
      var rows = e[1];
      var li = el("li");
      li.appendChild(el("strong", n(rows.length) + (rows.length === 1 ? " row: " : " rows: ")));
      li.appendChild(document.createTextNode(e[0] + " (row " + rows.slice(0, 8).join(", ") + (rows.length > 8 ? " and more" : "") + ")"));
      return li;
    });
    fill("try-skipped-kinds", items.length ? items : [el("li", "Nothing was left out. Every row was counted.")]);
    var body = el("tbody");
    skipped.slice(0, 100).forEach(function (s) { body.appendChild(row("td", [String(s.row), s.reason])); });
    var head = el("thead");
    head.appendChild(row("th", ["Row in the file", "Why"]));
    fill("try-skipped-table", [head, body]);
    set("try-skipped-count", skipped.length > 100 ? "The first 100 of " + n(skipped.length) + " rows" : "Row by row");
    show("try-skipped-rows", skipped.length > 0);
  }

  function drawRead(s, detected, order) {
    var headers = state.rows[state.headerRow] || [];
    var used = core.FIELDS.filter(function (f) { return state.map[f.key] !== undefined; })
      .map(function (f) { return f.label.toLowerCase() + " from “" + colName(headers, state.map[f.key]) + "”"; });
    var lines = [
      "Column names on row " + (state.headerRow + 1) + ". " + (used.length ? "Read: " + used.join(", ") + "." : "No column recognised yet."),
      state.order || detected.why
        ? "Dates: " + (order === "day_first" ? "day first" : "month first") + " where the year comes last. " + (state.order ? "You chose this." : detected.why)
        : "Dates: no doubt about day and month in this file."
    ];
    if (s.commas) lines.push(n(s.commas) + (s.commas === 1 ? " duration" : " durations") + " written with a decimal comma, read as a decimal.");
    if (s.result) {
      lines.push(n(s.result.rowsRead) + " rows read, " + n(s.result.stops) + " stops counted, " + n(s.result.skipped.length) + " left out." +
        (s.result.stops ? " First stop " + s.result.baseline.from + ", last " + s.result.baseline.to + "." : ""));
    }
    fill("try-read-lines", lines.map(function (t) { return el("li", t); }));
    show("try-read", true);
  }

  function drawResult(s) {
    var r = s.result;
    set("try-provenance", state.sample
      ? "Calculated in your browser from the made-up sample. No real plant."
      : "Calculated in your browser from your file. It was not sent anywhere.");
    set("try-stat-total", n(r.totalMinutes));
    set("try-stat-total-sub", n(r.stops) + " stops, " + r.baseline.from + " to " + r.baseline.to);
    set("try-stat-longest", n(s.longest.minutes) + " min");
    set("try-stat-longest-sub", short(s.longest.machine, 40) + ": " + short(s.longest.reason, 60) + " (" + s.longest.date + ", row " + s.longest.row + ")");
    set("try-stat-mean", n(r.mttrMinutes) + " min");
    fill("try-causes", s.causes.map(function (c) {
      var li = el("li");
      li.appendChild(el("p", short(c.machine, 40) + ": " + short(c.reason, 80), "try-cause"));
      li.appendChild(el("p", n(c.minutes) + " min lost, happened " + n(c.count) + " times, " +
        Math.round(c.minutes / r.totalMinutes * 100) + "% of all minutes", "try-sub"));
      return li;
    }));
    show("try-no-causes", s.causes.length === 0);
    $("try-roi").setAttribute("href", "roi.html#minutes_to_fix=" + r.mttrMinutes);
  }

  function draw() {
    var detected = T.detectOrder(state.rows, state.headerRow, state.map);
    var order = state.order || detected.order;
    $("try-order").value = order;
    var s = T.summarize(state.rows, state.headerRow, state.map, order);
    drawRead(s, detected, order);
    show("try-problem", !!s.problem);
    set("try-problem", s.problem ? s.problem.text : "");
    show("try-result", !s.problem);
    if (!s.problem) drawResult(s);
    show("try-skipped", !!s.result);
    if (s.result) drawSkipped(s.result.skipped);
  }

  function fail(message) {
    ["try-columns", "try-read", "try-problem", "try-result", "try-skipped"].forEach(function (id) { show(id, false); });
    state.rows = null;
    set("try-error", message);
    show("try-error", true);
  }

  function choose(file) {
    if (!file) return;
    var turn = ++state.turn;
    show("try-error", false);
    core.readFile(file).then(function (rows) {
      if (turn !== state.turn) return;
      load(rows, false);
    }).catch(function (e) {
      if (turn !== state.turn) return;
      fail(e && e.message && !(e instanceof RangeError) && !(e instanceof TypeError) ? e.message : "That file could not be read. Save it as CSV and try again.");
    });
  }

  $("try-file").addEventListener("change", function (e) { choose(e.target.files[0]); e.target.value = ""; });
  $("try-sample").addEventListener("click", function () {
    state.turn++;
    show("try-error", false);
    load(core.parseDelimited(T.SAMPLE), true);
  });
  // A file dropped anywhere on the page is read here, never opened by the browser.
  ["dragover", "drop"].forEach(function (type) {
    document.addEventListener(type, function (e) {
      e.preventDefault();
      $("try-drop").classList.toggle("is-over", type === "dragover");
      if (type === "drop" && e.dataTransfer) choose(e.dataTransfer.files[0]);
    });
  });
  document.addEventListener("dragleave", function (e) { if (!e.relatedTarget) $("try-drop").classList.remove("is-over"); });
  core.FIELDS.forEach(function (f) {
    $("col-" + f.key).addEventListener("change", function (e) {
      if (e.target.value === "") delete state.map[f.key]; else state.map[f.key] = Number(e.target.value);
      draw();
    });
  });
  $("try-order").addEventListener("change", function (e) { state.order = e.target.value; draw(); });
  $("try-header-row").addEventListener("change", function (e) {
    var h = Math.floor(Number(e.target.value)) - 1;
    if (h >= 0 && h < state.rows.length) useHeader(h); else e.target.value = state.headerRow + 1;
  });
  $("try-pdf").addEventListener("click", function () { window.print(); });
})();
