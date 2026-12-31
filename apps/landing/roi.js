/*
 * Downtime cost and ROI calculator (brief 134). Runs entirely in the browser: no network request, no cookie,
 * no storage. It mirrors packages/rules/src/rules/roi.py (the source of truth, also served at POST /public/roi);
 * apps/landing/tests checks this file against that module's golden vectors and the price book.
 * "Download as PDF" prints the page's one-page print layout (the browser's Save as PDF).
 * Rendering uses DOM methods only (textContent), never HTML strings.
 */
var RackloreRoi = (function () {
  "use strict";

  // Mirrors rules.pricing.PRICE_BOOK (checked by apps/landing/tests/test_roi_page.py).
  var BOOK = { first_line: 6000, extra_line: 3000, pilot_days: 30, max_lines: 200 };
  var WEEKS_PER_YEAR = 52;
  var ASSUMPTION_LABEL = "assumption, adjust to your plant";
  var DEFAULTS = { industry: "industrial", stops_per_month: 20, minutes_to_fix: 30, repeat_share_pct: 30, lines: 1,
                   fix_time_reduction_pct: 20, repeat_reduction_pct: 25 };

  // Mirrors rules.roi.INDUSTRIES and SOURCES: each figure quoted as published, tied to its own industry.
  var INDUSTRIES = [
    { key: "industrial", label: "Other industrial", cost_per_hour: 10000,
      url: "https://new.abb.com/news/detail/129763",
      citation: "ABB news release: most industrial respondents put sudden downtime at $10,000 to $500,000 per hour. " +
                "The default is the low end of that range." },
    { key: "fmcg", label: "FMCG / consumer packaged goods", cost_per_hour: 36000,
      url: "https://blog.siemens.com/2024/07/the-true-cost-of-an-hours-downtime-an-industry-analysis/",
      citation: "Siemens, The True Cost of Downtime 2024 (blog summary, July 2024): FMCG/CPG, about $36,000 per hour " +
                "of downtime." },
    { key: "automotive", label: "Automotive", cost_per_hour: 2300000,
      url: "https://assets.new.siemens.com/siemens/assets/api/uuid:1b43afb5-2d07-47f7-9eb7-893fe7d0bc59/TCOD-2024_original.pdf",
      citation: "Siemens, The True Cost of Downtime 2024: Automotive, $2.3 million per hour of downtime." },
    { key: "custom", label: "Your own figure", cost_per_hour: null, url: null,
      citation: "Your own cost per downtime hour." }
  ];
  var OWN_FIGURE = "Your plant's own cost per downtime hour.";

  function industry(key) {
    for (var i = 0; i < INDUSTRIES.length; i++) if (INDUSTRIES[i].key === key) return INDUSTRIES[i];
    return null;
  }

  function roundMoney(v) { return Math.floor(v + 0.5); }
  function round2(v) { return Math.floor(v * 100 + 0.5) / 100; }
  function num(v) { return String(v); }
  function money(v) { return "$" + roundMoney(v).toLocaleString("en-US"); }
  function linePrice(n) { return BOOK.first_line + (n - 1) * BOOK.extra_line; }

  function paybackWeeks(price, saving) {
    if (saving <= 0) return null;
    return Math.ceil(price * WEEKS_PER_YEAR * 10 / saving - 1e-9) / 10;
  }

  function weeksWord(w) { return w === 1 ? "week" : "weeks"; }

  function check(name, v, lo, hi) {
    if (typeof v !== "number" || !isFinite(v)) throw { field: name, message: name.replace(/_/g, " ") + " must be a number" };
    if (v < lo || v > hi) throw { field: name, message: name.replace(/_/g, " ") + " must be " + lo + " to " + hi };
    return v;
  }

  function hoursAfter(stopsYear, minutes, repeat, fixPct, repPct) {
    var stopsAfter = stopsYear * (1 - (repeat / 100) * (repPct / 100));
    var minutesAfter = minutes * (1 - fixPct / 100);
    return [stopsAfter, minutesAfter, stopsAfter * minutesAfter / 60];
  }

  /** Same inputs and the same operation order as rules.roi.calculate. Throws {field, message} on a bad input. */
  function calculate(inp) {
    var stops = check("stops_per_month", inp.stops_per_month, 0, 10000);
    var minutes = check("minutes_to_fix", inp.minutes_to_fix, 0, 10080);
    var repeat = check("repeat_share_pct", inp.repeat_share_pct, 0, 100);
    var fixPct = check("fix_time_reduction_pct", inp.fix_time_reduction_pct == null ? 20 : inp.fix_time_reduction_pct, 0, 100);
    var repPct = check("repeat_reduction_pct", inp.repeat_reduction_pct == null ? 25 : inp.repeat_reduction_pct, 0, 100);
    var lines = inp.lines == null ? 1 : inp.lines;
    if (typeof lines !== "number" || Math.floor(lines) !== lines || lines < 1 || lines > BOOK.max_lines) {
      throw { field: "lines", message: "lines must be 1 to " + BOOK.max_lines };
    }
    var ind = industry(inp.industry || "industrial");
    if (!ind) throw { field: "industry", message: "pick an industry" };
    var cph, source;
    if (inp.cost_per_hour != null) {
      cph = check("cost_per_hour", inp.cost_per_hour, 0, 100000000);
      source = { citation: OWN_FIGURE, url: null };
    } else if (ind.cost_per_hour == null) {
      throw { field: "cost_per_hour", message: "enter your cost per hour of downtime" };
    } else {
      cph = ind.cost_per_hour;
      source = { citation: ind.citation, url: ind.url };
    }

    var stopsYear = stops * 12 * lines;
    var hoursToday = stopsYear * minutes / 60;
    var costToday = roundMoney(hoursToday * cph);
    var after = hoursAfter(stopsYear, minutes, repeat, fixPct, repPct);
    var hoursSaved = hoursToday - after[2];
    var saving = roundMoney(hoursSaved * cph);
    var price = linePrice(lines);
    var weeks = paybackWeeks(price, saving);

    var halfFix = fixPct / 2, halfRep = repPct / 2;
    var halfAfter = hoursAfter(stopsYear, minutes, repeat, halfFix, halfRep);
    var halfSaving = roundMoney((hoursToday - halfAfter[2]) * cph);
    var halfWeeks = paybackWeeks(price, halfSaving);
    var halfPayback = halfWeeks === null ? "no payback" : "payback in " + num(halfWeeks) + " " + weeksWord(halfWeeks);

    return {
      cost_per_hour: cph, cost_source: source, lines: lines,
      downtime_hours_today: round2(hoursToday), downtime_cost_today: costToday,
      downtime_hours_after: round2(after[2]), hours_saved: round2(hoursSaved),
      saving_per_year: saving, price_per_year: price, payback_weeks: weeks,
      payback_text: weeks === null ? "No payback: these assumptions give no saving."
                                   : "Payback in " + num(weeks) + " " + weeksWord(weeks) + ".",
      half_saving_per_year: halfSaving, half_payback_weeks: halfWeeks,
      sensitivity_text: "At half these effects (" + num(halfFix) + "% shorter fixes, " + num(halfRep) +
        "% fewer repeat stops): saving " + money(halfSaving) + " a year, " + halfPayback + ".",
      formulas: [
        "Downtime cost a year today: " + num(stops) + " stops x 12 months x " + lines + " line" + (lines === 1 ? "" : "s") +
          " x " + num(minutes) + " min / 60 = " + num(round2(hoursToday)) + " h x " + money(cph) + " = " + money(costToday),
        "Downtime with the assumed effects: " + num(round2(stopsYear)) + " stops x (1 - " + num(repeat) + "% x " + num(repPct) +
          "%) x " + num(minutes) + " min x (1 - " + num(fixPct) + "%) / 60 = " + num(round2(after[2])) + " h",
        "Estimated saving a year: (" + num(round2(hoursToday)) + " - " + num(round2(after[2])) + ") h x " + money(cph) +
          " = " + money(saving),
        "Racklore price a year: " + money(BOOK.first_line) + " + " + (lines - 1) + " x " + money(BOOK.extra_line) +
          " = " + money(price),
        "Payback: " + (weeks === null ? "no saving, so no payback"
                                      : money(price) + " / (" + money(saving) + " / 52) = " + num(weeks) + " " + weeksWord(weeks))
      ]
    };
  }

  return { BOOK: BOOK, DEFAULTS: DEFAULTS, INDUSTRIES: INDUSTRIES, ASSUMPTION_LABEL: ASSUMPTION_LABEL,
           calculate: calculate, money: money, industry: industry };
})();

if (typeof module !== "undefined" && module.exports) module.exports = RackloreRoi;

(function () {
  "use strict";
  if (typeof document === "undefined") return;
  var form = document.getElementById("roi-form");
  if (!form) return;
  var R = RackloreRoi;

  function $(id) { return document.getElementById(id); }
  function set(id, text) { var el = $(id); if (el) el.textContent = text; }
  function value(id) {
    var raw = $(id).value.trim();
    return raw === "" ? null : Number(raw);
  }

  function syncIndustry() {
    var ind = R.industry($("industry").value);
    var cost = $("cost_per_hour");
    cost.placeholder = ind && ind.cost_per_hour != null ? String(ind.cost_per_hour) : "Enter your figure";
    cost.required = !ind || ind.cost_per_hour == null;
  }

  function render() {
    var err = $("roi-error");
    var inputs = {
      industry: $("industry").value, cost_per_hour: value("cost_per_hour"),
      stops_per_month: value("stops_per_month"), minutes_to_fix: value("minutes_to_fix"),
      repeat_share_pct: value("repeat_share_pct"), lines: value("lines"),
      fix_time_reduction_pct: value("fix_time_reduction_pct"), repeat_reduction_pct: value("repeat_reduction_pct")
    };
    var r;
    try {
      r = R.calculate(inputs);
    } catch (e) {
      err.textContent = "Check " + String(e.field || "the inputs").replace(/_/g, " ") + ": " + (e.message || "");
      err.hidden = false;
      $("roi-results").setAttribute("aria-busy", "true");
      return;
    }
    err.hidden = true;
    $("roi-results").removeAttribute("aria-busy");
    set("out-cost", R.money(r.downtime_cost_today));
    set("out-hours", r.downtime_hours_today + " hours of unplanned downtime a year");
    set("out-saving", R.money(r.saving_per_year));
    set("out-saving-hours", r.hours_saved + " hours a year, on the assumptions below");
    // No price or payback on the public site: prices are quoted after a pilot (investor and buyer feedback, Dec 9).
    set("out-sensitivity", "At half these effects: saving " + R.money(r.half_saving_per_year) + " a year.");
    set("out-cost-source", "Cost per hour " + R.money(r.cost_per_hour) + ": " + r.cost_source.citation);
    var link = $("out-cost-link");
    if (r.cost_source.url) { link.href = r.cost_source.url; link.hidden = false; } else { link.hidden = true; }
    var list = $("out-formulas");
    while (list.firstChild) list.removeChild(list.firstChild);
    r.formulas.filter(function (f) { return !/^(Racklore price|Payback)/.test(f); }).forEach(function (f) {
      var li = document.createElement("li");
      li.textContent = f;
      list.appendChild(li);
    });
    set("print-date", new Date().toISOString().slice(0, 10));
  }

  $("industry").addEventListener("change", function () { syncIndustry(); render(); });
  form.addEventListener("input", render);
  form.addEventListener("submit", function (e) { e.preventDefault(); render(); });
  $("roi-reset").addEventListener("click", function () {
    $("fix_time_reduction_pct").value = R.DEFAULTS.fix_time_reduction_pct;
    $("repeat_reduction_pct").value = R.DEFAULTS.repeat_reduction_pct;
    render();
  });
  $("roi-pdf").addEventListener("click", function () { render(); window.print(); });
  // The stop log page (try.html) hands its average minutes per stop over in the address, only when asked (brief 388).
  var fromTry = /^#minutes_to_fix=(\d+(\.\d+)?)$/.exec(window.location.hash);
  if (fromTry && Number(fromTry[1]) <= 10080) {
    $("minutes_to_fix").value = fromTry[1];
    set("roi-from-try", "Average minutes to fix is now " + fromTry[1] + ", taken from your stop log page. The other figures are still examples.");
    $("roi-from-try").hidden = false;
  }
  syncIndustry();
  render();
})();
