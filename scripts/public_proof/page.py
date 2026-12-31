"""Render ``apps/landing/proof.html`` ("Proof on public data") from ``docs/public-proof/results.json`` (brief 160).

Every number on the page is a ``<span data-proof="dotted.path" data-fmt="...">`` taken from the results, so a test
can check the page against the file. The words around the numbers are chosen from the numbers (for example "lower"
or "higher" than the baseline), never written by hand after the fact. Plain HTML, no script, the site's styles.
"""
from __future__ import annotations

import html
from pathlib import Path
from typing import Any

NA = "n/a"


def get(results: dict, path: str) -> Any:
    cur: Any = results
    for part in path.split("."):
        cur = cur[int(part)] if isinstance(cur, list) else cur[part]
    return cur


def fmt(value: Any, kind: str) -> str:
    """The one formatter for page numbers (apps/landing/tests/test_proof_page.py mirrors it)."""
    if value is None:
        return NA
    if kind == "text":
        return str(value)
    v = float(value)
    if kind == "int":
        return f"{int(round(v)):,}"
    if kind == "d1":
        return f"{v:,.1f}"
    if kind == "d2":
        return f"{v:,.2f}"
    if kind == "pct":                     # a share 0..1
        return f"{v * 100:.0f}%"
    if kind == "chg":                     # a change already in percent
        return f"{v:+.0f}%".replace("+0%", "0%")
    raise ValueError(kind)


class Page:
    def __init__(self, results: dict) -> None:
        self.r = results

    def n(self, path: str, kind: str = "d1") -> str:
        v = get(self.r, path)
        return f'<span data-proof="{html.escape(path)}" data-fmt="{kind}">{html.escape(fmt(v, kind))}</span>'

    def v(self, path: str) -> Any:
        return get(self.r, path)


def _credit(p: Page, key: str, what: str) -> str:
    ds = p.v(f"datasets.{key}")
    authors = ", ".join(ds["authors"])
    return (f'<p class="proof-credit">Data: <a href="{ds["url"]}" rel="noopener">{html.escape(ds["title"])}</a>, '
            f'{html.escape(authors)}{html.escape(what)}. Zenodo, {ds["published"][:4]}, version '
            f'{html.escape(ds["version"])}, DOI <a href="{ds["url"]}" rel="noopener">{ds["doi"]}</a>. Licensed '
            f'<a href="https://creativecommons.org/licenses/by/4.0/" rel="noopener">CC BY 4.0</a>. We use the files '
            f'as published, unchanged; this page is our analysis, not the authors\'.</p>')


def _impact(p: Page) -> str:
    ours = p.v("heavy_clay.impact.ours.recovered_minutes_per_month")
    ind = p.v("heavy_clay.impact.independent.recovered_minutes_per_month")
    gap_pct = p.v("heavy_clay.impact.gap_pct")
    if ours is None:
        verdict = "The rule gave no number for these windows; see the limits below."
    else:
        size = abs(gap_pct) if gap_pct is not None else None
        word = "higher" if ours > ind else "lower" if ours < ind else "the same as"
        verdict = (f"Our number is {p.n('heavy_clay.impact.gap_minutes_per_month')} minutes per month "
                   f"{word if word == 'the same as' else word + ' than'} the plant's own OEE record "
                   f"({p.n('heavy_clay.impact.gap_pct', 'd1')}% of it)."
                   if size is not None else "")
    imp = "heavy_clay.import"
    return f"""
    <section class="section" id="impact" aria-labelledby="impact-title">
      <div class="wrap">
        <div class="section-head">
          <p class="kicker">Test 1 · Heavy clay brick line</p>
          <h2 id="impact-title">Downtime minutes recovered, against the plant's own OEE record.</h2>
          <p class="section-lede">A brick plant logged every stop on its extrusion and cutting line for a few months,
          ran a Lean Six Sigma project, then logged again. Its monitoring system also exported daily OEE, with the
          unplanned stop time per day. We imported both stop logs the way a pilot plant would and let our impact rule
          compute the one number we report in a pilot.</p>
        </div>
        {_credit(p, "heavy_clay", " (University of Cyprus)")}
        <dl class="proof-stats">
          <div class="proof-stat is-ours"><dt>Racklore, from the stop logs</dt>
            <dd>{p.n("heavy_clay.impact.ours.recovered_minutes_per_month")}</dd>
            <dd class="proof-sub">downtime minutes recovered per month</dd></div>
          <div class="proof-stat"><dt>Independent, from the OEE exports</dt>
            <dd>{p.n("heavy_clay.impact.independent.recovered_minutes_per_month")}</dd>
            <dd class="proof-sub">the same quantity from the daily unplanned stop time</dd></div>
          <div class="proof-stat"><dt>Gap</dt>
            <dd>{p.n("heavy_clay.impact.gap_minutes_per_month")}</dd>
            <dd class="proof-sub">minutes per month ({p.n("heavy_clay.impact.gap_pct", "d1")}% of the independent number)</dd></div>
        </dl>
        <p class="proof-text">{verdict} <strong>Where the gap comes from.</strong> The stop logs give start and end
        times to the whole minute, and a separate duration column, <code>StopDuration(min)</code>, to a tenth of a
        minute. Our table import now takes that duration whenever it agrees with end minus start within a minute.
        Between the log's own duration column and what Racklore stored, {p.n("heavy_clay.impact.rounding.minutes_lost_before")}
        unplanned minutes differ before ({p.n("heavy_clay.impact.rounding.per_stop_before", "d2")} per stop) and
        {p.n("heavy_clay.impact.rounding.minutes_lost_after")} after ({p.n("heavy_clay.impact.rounding.per_stop_after", "d2")}
        per stop); what is left of the gap is the stop log and the OEE exports counting slightly different time
        (table below). Our first run, before that importer fix, rebuilt every duration from the minute-rounded times
        and showed a gap of {p.n("heavy_clay.impact.history_public_proof_1.gap_minutes_per_month")} minutes per month
        ({p.n("heavy_clay.impact.history_public_proof_1.gap_pct", "d1")}%).</p>
        <div class="proof-table-wrap">
          <table class="proof-table">
            <caption>Both sides, per 30 calendar days of each campaign</caption>
            <thead><tr><th scope="col">Measure</th><th scope="col">Before</th><th scope="col">After</th></tr></thead>
            <tbody>
              <tr><td>Campaign dates</td><td>{p.n("heavy_clay.files.before.first_day", "text")} to {p.n("heavy_clay.files.before.last_day", "text")}</td><td>{p.n("heavy_clay.files.after.first_day", "text")} to {p.n("heavy_clay.files.after.last_day", "text")}</td></tr>
              <tr><td>Unplanned downtime, Racklore (min per month)</td><td class="is-ours">{p.n("heavy_clay.impact.ours.before_minutes_per_month")}</td><td class="is-ours">{p.n("heavy_clay.impact.ours.after_minutes_per_month")}</td></tr>
              <tr><td>Unplanned downtime, OEE exports (min per month)</td><td>{p.n("heavy_clay.impact.independent.before_minutes_per_month")}</td><td>{p.n("heavy_clay.impact.independent.after_minutes_per_month")}</td></tr>
              <tr><td>Unplanned minutes per shift-day, Racklore</td><td class="is-ours">{p.n("heavy_clay.impact.per_shift_day.racklore_before")}</td><td class="is-ours">{p.n("heavy_clay.impact.per_shift_day.racklore_after")}</td></tr>
              <tr><td>Unplanned minutes per shift-day, the log's own duration column</td><td>{p.n("heavy_clay.impact.per_shift_day.stop_log_duration_column_before")}</td><td>{p.n("heavy_clay.impact.per_shift_day.stop_log_duration_column_after")}</td></tr>
              <tr><td>Unplanned minutes per shift-day, OEE exports</td><td>{p.n("heavy_clay.impact.per_shift_day.oee_before")}</td><td>{p.n("heavy_clay.impact.per_shift_day.oee_after")}</td></tr>
              <tr><td>Unplanned stops counted</td><td>{p.n("heavy_clay.impact.ours.stops_before", "int")}</td><td>{p.n("heavy_clay.impact.ours.stops_after", "int")}</td></tr>
              <tr><td>Mean minutes from stop to running again (MTTR)</td><td>{p.n("heavy_clay.impact.ours.mttr_before_minutes")}</td><td>{p.n("heavy_clay.impact.ours.mttr_after_minutes")}</td></tr>
              <tr><td>Repeat stops (same fault, same place, within 14 days)</td><td>{p.n("heavy_clay.impact.ours.repeat_stops_before", "int")}</td><td>{p.n("heavy_clay.impact.ours.repeat_stops_after", "int")}</td></tr>
              <tr><td>Stop log rows imported</td><td>{p.n(imp + ".before.imported", "int")} of {p.n(imp + ".before.data_rows", "int")}</td><td>{p.n(imp + ".after.imported", "int")} of {p.n(imp + ".after.data_rows", "int")}</td></tr>
            </tbody>
          </table>
        </div>
        <p class="proof-text"><strong>What we ran.</strong> Both stop logs went through our table import as one line,
        one machine per stop location. Our fixed rules placed the dates, start and end times, duration and stop type
        by themselves; a person had to confirm three columns they could not place (stop reason, stop location, stop
        group) and correct one they misread (a product code read as a fault code). Planned and unplanned stops were
        kept exactly as the plant's log labels them. The impact rule then compared the two campaigns, per 30 days.
        The OEE side uses nothing of ours: the sum of the exported unplanned stop seconds, divided the same way.</p>
      </div>
    </section>"""


def _fix_first(p: Page) -> str:
    rows = []
    for i, _ in enumerate(p.v("heavy_clay.what_to_fix_first.top")):
        b = f"heavy_clay.what_to_fix_first.top.{i}"
        rows.append(f'<tr><td>{i + 1}. {p.n(b + ".label", "text")}</td><td>{p.n(b + ".before_minutes_per_month")}</td>'
                    f'<td>{p.n(b + ".after_minutes_per_month")}</td><td>{p.n(b + ".change_pct", "chg")}</td></tr>')
    locs = []
    for i, _ in enumerate(p.v("heavy_clay.what_to_fix_first.by_location")):
        b = f"heavy_clay.what_to_fix_first.by_location.{i}"
        locs.append(f'<tr><td>{p.n(b + ".label", "text")}</td><td>{p.n(b + ".before_minutes_per_month")}</td>'
                    f'<td>{p.n(b + ".after_minutes_per_month")}</td><td>{p.n(b + ".change_pct", "chg")}</td></tr>')
    return f"""
    <section class="section section-alt" id="fix-first" aria-labelledby="fix-first-title">
      <div class="wrap">
        <div class="section-head">
          <p class="kicker">Test 2 · Same brick line</p>
          <h2 id="fix-first-title">What to fix first, ranked from the "before" log alone.</h2>
          <p class="section-lede">Our line overview ranks losses by unplanned minutes, place and reason. We ranked the
          "before" log only, as if the plant had opened Racklore before its project, then looked at what happened to
          those losses afterwards.</p>
        </div>
        <div class="proof-table-wrap">
          <table class="proof-table">
            <caption>Top {len(rows)} losses in the "before" log, unplanned minutes per 30 days</caption>
            <thead><tr><th scope="col">Loss (place · reason)</th><th scope="col">Before</th><th scope="col">After</th><th scope="col">Change</th></tr></thead>
            <tbody>
              {"".join(rows)}
            </tbody>
          </table>
        </div>
        <p class="proof-text">Together these {len(rows)} losses went from
        {p.n("heavy_clay.what_to_fix_first.top_before_minutes_per_month")} to
        {p.n("heavy_clay.what_to_fix_first.top_after_minutes_per_month")} minutes per month
        ({p.n("heavy_clay.what_to_fix_first.top_change_pct", "chg")}). <strong>That improvement is the plant's own
        work, from its Lean Six Sigma project. Racklore played no part in it.</strong> This test only asks whether
        our ranking pointed at losses that mattered.</p>
        <p class="proof-text">The dataset's authors note that stop reasons were renamed between the two campaigns, so
        a reason that seems to vanish may only have a new name. Stop locations were recorded the same way in both, so
        here is the same comparison by place:</p>{_relabels(p)}
        <div class="proof-table-wrap">
          <table class="proof-table">
            <caption>Unplanned minutes per 30 days, by stop location</caption>
            <thead><tr><th scope="col">Location</th><th scope="col">Before</th><th scope="col">After</th><th scope="col">Change</th></tr></thead>
            <tbody>
              {"".join(locs)}
            </tbody>
          </table>
        </div>
      </div>
    </section>"""


def _relabels(p: Page) -> str:
    items = []
    for i, x in enumerate(p.v("heavy_clay.what_to_fix_first.relabels")):
        b = f"heavy_clay.what_to_fix_first.relabels.{i}"
        was = " / ".join(x["before_logged_as"])
        items.append(f"<p class=\"proof-text\"><strong>A rename we found.</strong> At {p.n(b + '.location', 'text')}, "
                     f"\"{p.n(b + '.after_stop', 'text')}\" is a new stop reason after the project. In the before log, "
                     f"{p.n(b + '.before_stops', 'int')} stops ({p.n(b + '.before_minutes')} min) were logged as "
                     f"{html.escape(was)} with \"{html.escape(x['after_stop'])}\" in the free-text note. After: "
                     f"{p.n(b + '.after_stops', 'int')} stops ({p.n(b + '.after_minutes')} min). So a drop of "
                     f"{html.escape(was)} at this place to zero is mostly a new label, and the like-for-like change is "
                     f"the one in this sentence.</p>")
    return "".join(items)


# "Roughly level": typical errors within 0.1 min and coverage within 5 points of each other.
LEVEL_ERROR_MINUTES = 0.1
LEVEL_COVERAGE = 0.05


def _coverage(p: Page) -> str:
    """Whether the checks read every row, from the results (they read at most 20,000 rows in our first run)."""
    keys = ["heavy_clay.input_checks.before", "heavy_clay.input_checks.after"] + [
        f"piade.input_checks.{m}" for m in p.v("piade.input_checks")]
    missed = sum(p.v(k + ".not_checked") or 0 for k in keys)
    h = "heavy_clay.impact.history_public_proof_1"
    then = (f"In our first run the checks read at most {p.n(h + '.row_cap', 'int')} rows of one import, so "
            f"{p.n(h + '.piade_s_1_not_checked', 'int')} of {p.n(h + '.piade_s_1_stops', 'int')} stops on the largest "
            "machine were never checked.")
    if missed == 0:
        return (f"Every unplanned stop of every import was checked, including all "
                f"{p.n('piade.input_checks.s_1.checked', 'int')} on the largest machine. " + then
                + " The checks now read an import in pages, up to a safety limit of "
                f"{p.n('heavy_clay.input_checks.before.row_cap', 'int')} rows.")
    return (f"Some stops were not checked: the checks read at most "
            f"{p.n('heavy_clay.input_checks.before.row_cap', 'int')} rows of one import. " + then)


def _backtest(p: Page) -> str:
    o = "piade.backtest.overall"
    app_e, base_e = p.v(o + ".app.median_abs_error_minutes"), p.v(o + ".baseline_same_stops.median_abs_error_minutes")
    app_c, base_c = p.v(o + ".app.upper_bound_coverage"), p.v(o + ".baseline_same_stops.upper_bound_coverage")
    if app_e is None or base_e is None:
        err_words = "There were too few estimates to compare."
    else:
        err_words = ("Our typical error was " + ("lower than" if app_e < base_e else "higher than" if app_e > base_e
                                                  else "the same as") + " the simple baseline's.")
    if app_c is not None and base_c is not None:
        cov_words = (" Our stated upper bound held " + ("more" if app_c > base_c else "less" if app_c < base_c
                                                         else "as") + (" often than" if app_c != base_c else " often as")
                     + " the baseline's.")
    else:
        cov_words = ""
    if None not in (app_e, base_e, app_c, base_c):
        level = abs(app_e - base_e) <= LEVEL_ERROR_MINUTES and abs(app_c - base_c) <= LEVEL_COVERAGE
        cov_words += (" Taken together, Racklore's estimate is roughly level with the simple baseline on this data,"
                      " not clearly better." if level else "")
    rows = []
    for m in p.v("piade.backtest.by_machine"):
        b = f"piade.backtest.by_machine.{m}"
        rows.append(f'<tr><td>{html.escape(m)}</td><td>{p.n(b + ".stops", "int")}</td><td>{p.n(b + ".estimated", "int")}</td>'
                    f'<td>{p.n(b + ".actual_median_minutes", "d2")}</td>'
                    f'<td class="is-ours">{p.n(b + ".app.median_abs_error_minutes", "d2")}</td>'
                    f'<td>{p.n(b + ".baseline_same_stops.median_abs_error_minutes", "d2")}</td>'
                    f'<td class="is-ours">{p.n(b + ".app.upper_bound_coverage", "pct")}</td>'
                    f'<td>{p.n(b + ".baseline_same_stops.upper_bound_coverage", "pct")}</td></tr>')
    return f"""
    <section class="section" id="back-up-time" aria-labelledby="back-up-title">
      <div class="wrap">
        <div class="section-head">
          <p class="kicker">Test 3 · Five packaging machines</p>
          <h2 id="back-up-title">"Usually running again in about ..." checked against what really happened.</h2>
          <p class="section-lede">When a stop starts, Racklore says how long the line usually takes to run again, from
          the same machine's past stops with the same fault. We replayed about two years of real stops in time order.
          For each one we asked for the estimate at the moment it started, using only earlier stops, and compared it
          with how long it really lasted. To keep the run short we estimated a fixed random sample: up to
          {p.n("piade.sample_info.per_machine", "int")} stops per machine, {p.n("piade.sample_info.sampled", "int")} of
          {p.n("piade.sample_info.of_stops", "int")} stops (seed "{p.n("piade.sample_info.seed", "text")}", the same
          sample every run). Every estimate still used all earlier stops of its machine, sampled or not.</p>
        </div>
        {_credit(p, "piade", "")}
        <dl class="proof-stats">
          <div class="proof-stat is-ours"><dt>Typical error, Racklore</dt>
            <dd>{p.n(o + ".app.median_abs_error_minutes", "d2")}</dd>
            <dd class="proof-sub">minutes (median of the absolute error)</dd></div>
          <div class="proof-stat"><dt>Typical error, simple baseline</dt>
            <dd>{p.n(o + ".baseline_same_stops.median_abs_error_minutes", "d2")}</dd>
            <dd class="proof-sub">minutes, from the median of all earlier stops on the machine</dd></div>
          <div class="proof-stat"><dt>Stops with an estimate</dt>
            <dd>{p.n(o + ".estimated", "int")}</dd>
            <dd class="proof-sub">of {p.n(o + ".stops", "int")} sampled stops; the rest had too little history and got no number</dd></div>
        </dl>
        <p class="proof-text">{err_words}{cov_words} The upper bound is the top of the range we show (the 75th
        percentile of the past stops used), so about 75% is what a well-calibrated range should reach. Racklore
        covered {p.n(o + ".app.upper_bound_coverage", "pct")} of real durations; the baseline covered
        {p.n(o + ".baseline_same_stops.upper_bound_coverage", "pct")}.</p>
        <div class="proof-table-wrap">
          <table class="proof-table">
            <caption>By machine. Error in minutes; covered = real duration at or under the stated upper bound</caption>
            <thead><tr><th scope="col">Machine</th><th scope="col">Sampled</th><th scope="col">Estimated</th>
              <th scope="col">Median real stop</th><th scope="col">Error, Racklore</th><th scope="col">Error, baseline</th>
              <th scope="col">Covered, Racklore</th><th scope="col">Covered, baseline</th></tr></thead>
            <tbody>
              {"".join(rows)}
            </tbody>
          </table>
        </div>
        <p class="proof-text"><strong>What we ran.</strong> Each "downtime" interval in the data became a stop: the
        machine is the equipment ID, the fault code is the alarm. Idle, production, slow running and scheduled
        downtime are not stops. Each machine was imported as its own line through our table import, then our rule
        was asked for every stop in time order. We checked that no estimate used a stop that had not started yet
        ({p.n(o + ".leaks.used_started_after", "int")} found) or had not ended yet
        ({p.n(o + ".leaks.used_still_running", "int")} found).</p>
      </div>
    </section>"""


def _checks(p: Page) -> str:
    rows = []
    for key, label in (("heavy_clay.input_checks.before", "Brick line, before"),
                       ("heavy_clay.input_checks.after", "Brick line, after")):
        rows.append((key, label))
    for m in p.v("piade.input_checks"):
        rows.append((f"piade.input_checks.{m}", f"Packaging machine {m}"))
    rules = sorted({r for k, _ in rows for r in p.v(k + ".flags_by_rule")})
    head = "".join(f'<th scope="col">{html.escape(r.replace("_", " "))}</th>' for r in rules)
    body = []
    for k, label in rows:
        cells = "".join(f'<td>{p.n(f"{k}.flags_by_rule.{r}", "int") if r in p.v(k + ".flags_by_rule") else "0"}</td>'
                        for r in rules)
        body.append(f'<tr><td>{html.escape(label)}</td><td>{p.n(k + ".unplanned_in_import", "int")}</td><td>{p.n(k + ".checked", "int")}</td>'
                    f'<td>{p.n(k + ".flagged_rows", "int")}</td>{cells}</tr>')
    return f"""
    <section class="section section-alt" id="input-checks" aria-labelledby="checks-title">
      <div class="wrap">
        <div class="section-head">
          <p class="kicker">Test 4 · Both datasets</p>
          <h2 id="checks-title">Which rows our input checks would ask a person about.</h2>
          <p class="section-lede">After an import, fixed rules flag rows that look unusual for that line (very long
          stops, overlaps, stops far outside the line's own history) so a person can keep, fix or exclude them. Here
          we only count the flags. Nothing was excluded: every number above uses every row. {_coverage(p)}</p>
        </div>
        <div class="proof-table-wrap">
          <table class="proof-table">
            <caption>Unplanned stops checked, rows flagged, and flags by rule (a row can have more than one)</caption>
            <thead><tr><th scope="col">Import</th><th scope="col">Unplanned stops</th><th scope="col">Checked</th><th scope="col">Flagged</th>{head}</tr></thead>
            <tbody>
              {"".join(body)}
            </tbody>
          </table>
        </div>
      </div>
    </section>"""


def _limits(p: Page) -> str:
    items = [
        "Two datasets, two plants, neither a bottling line. Results on other lines will differ.",
        "Neither plant used Racklore. These are replays of records after the fact, not a pilot: nobody acted on our "
        "numbers, so they say nothing about whether Racklore shortens stops.",
        "The brick line's stop times are local plant time; we read them as UTC. Every stop falls inside one day "
        "shift, so no stop moves to another day.",
        "The two brick-line campaigns are different lengths and seasons; both sides of every comparison are divided "
        "per 30 calendar days in the same way.",
        f"The packaging backtest is a fixed random sample of {p.n('piade.sample_info.sampled', 'int')} of "
        f"{p.n('piade.sample_info.of_stops', 'int')} stops ({p.n('piade.sample_info.per_machine', 'int')} per machine), "
        "not every stop. We first planned "
        f"{p.n('piade.sample_info.reduced_from', 'int')} per machine; runs of that size were stopped because the "
        "computer running them was low on memory, so we halved the sample. The sample and its seed are in the "
        "results file.",
        "In the packaging data half of the stops last under a minute. The back-up time rule was built for stops "
        "a person attends; short automatic stops pull its typical error down.",
        "Our table import keeps times to the second. The packaging data has milliseconds, so stops that started "
        "within the same second on one machine were stored as one "
        f"({sum(p.v(f'piade.import.{m}.merged_on_import') for m in p.v('piade.import'))} of "
        f"{p.n('piade.downtime_stops', 'int')} stops).",
    ]
    named = {}
    for side in ("before", "after"):
        for name, n in p.v(f"heavy_clay.import.{side}.unmatched_unplanned_by_name").items():
            if name != "(blank)" and not name.isascii():
                named[name] = named.get(name, 0) + n
    if named:
        items.append(f"{sum(named.values())} unplanned brick-line stop(s) at {len(named)} place(s) named in non-Latin "
                     "script were not matched to their machine by our import, although machines with exactly those "
                     "names existed. They still count for the line, not for the place.")
    errs = p.v("errors")
    if errs:
        items.append(f"{len(errs)} step(s) failed on the real data; they are listed in the results file.")
    lis = "".join(f"<li>{html.escape(x) if '<span' not in x else x}</li>" for x in items)
    return f"""
    <section class="section" id="limits" aria-labelledby="limits-title">
      <div class="wrap">
        <div class="section-head">
          <p class="kicker">Honestly</p>
          <h2 id="limits-title">What this does not show.</h2>
        </div>
        <ul class="proof-limits">{lis}</ul>
        <p class="proof-fine">Method {html.escape(p.v("method_version"))}; rules
        {html.escape(", ".join(f"{k} {v}" for k, v in p.v("rules").items()))}. Every number on this page comes from
        one run of our replay script on the files as published, checked by SHA-256, and is the same on every run.
        Files used: {_files(p)}.</p>
      </div>
    </section>"""


def _files(p: Page) -> str:
    out = []
    for key in ("heavy_clay", "piade"):
        for name, f in p.v(f"datasets.{key}.files").items():
            out.append(f"{html.escape(name)} <code>{f['sha256'][:12]}</code>")
    return "; ".join(out)


HEADER = """  <header class="site-header is-solid">
    <div class="wrap header-inner">
      <a class="wordmark" href="index.html" aria-label="Racklore home">
        <svg class="logo-mark" width="28" height="28" viewBox="0 0 24 24" aria-hidden="true"><rect x="0.75" y="0.75" width="22.5" height="22.5" fill="none" stroke="currentColor" stroke-width="1.5"/><rect x="6" y="6" width="2.8" height="12" fill="#e8890c"/><rect x="10.6" y="6" width="2.8" height="12" fill="#e8890c"/><rect x="15.2" y="6" width="2.8" height="12" fill="currentColor"/></svg>
        <span>Racklore</span>
      </a>
      <nav class="site-nav" aria-label="Main">
        <a href="index.html#tour">Product</a>
        <a href="pricing.html">Pilot program</a>
        <a href="proof.html" aria-current="page">Proof</a>
        <a href="security.html">Security</a>
        <a href="customers.html">Customers</a>
        <a href="about.html">About</a>
      </nav>
      <details class="menu">
        <summary>Menu</summary>
        <nav aria-label="Main menu">
          <a href="index.html#tour">Product</a>
          <a href="pricing.html">Pilot program</a>
          <a href="proof.html" aria-current="page">Proof</a>
          <a href="security.html">Security</a>
          <a href="customers.html">Customers</a>
          <a href="about.html">About</a>
        </nav>
      </details>
      <a class="btn btn-outline btn-sm" href="index.html#waitlist">Join the waitlist</a>
    </div>
  </header>"""

FOOTER = """  <footer class="site-footer dark">
    <div class="wrap footer-inner">
      <div class="footer-cols">
        <nav class="footer-col" aria-label="Racklore">
          <p class="footer-head"><a class="wordmark" href="index.html" aria-label="Racklore home"><svg class="logo-mark" width="28" height="28" viewBox="0 0 24 24" aria-hidden="true"><rect x="0.75" y="0.75" width="22.5" height="22.5" fill="none" stroke="currentColor" stroke-width="1.5"/><rect x="6" y="6" width="2.8" height="12" fill="#e8890c"/><rect x="10.6" y="6" width="2.8" height="12" fill="#e8890c"/><rect x="15.2" y="6" width="2.8" height="12" fill="currentColor"/></svg><span>Racklore</span></a></p>
          <a href="about.html">About</a>
          <a href="customers.html">Customers</a>
          <a href="integrators.html">Integrators</a>
        </nav>
        <nav class="footer-col" aria-label="Product">
          <p class="footer-head">Product</p>
          <a href="index.html#how">How it works</a>
          <a href="index.html#line-main">Line main</a>
          <a href="index.html#cap-kpis">OEE and KPIs</a>
          <a href="index.html#cap-troubleshooting">Troubleshooting</a>
          <a href="index.html#cap-spares">Spares</a>
          <a href="testing.html">How we test</a>
        </nav>
        <nav class="footer-col" aria-label="Use cases">
          <p class="footer-head">Use cases</p>
          <a href="index.html#for-owners">Line owners</a>
          <a href="index.html#for-maintenance">Maintenance</a>
          <a href="index.html#for-controls">Controls engineers</a>
        </nav>
        <nav class="footer-col" aria-label="Company">
          <p class="footer-head">Company</p>
          <a href="security.html">Security</a>
          <a href="pricing.html">Pilot program</a>
          <a href="index.html#contact">Contact</a>
        </nav>
      </div>
      <div class="footer-bottom">
        <p class="footer-fine">© 2026 Racklore · The AI partner for line owners · Read-only · No tracking, no cookies</p>
        <p class="footer-legal"><a href="about.html#data">Privacy</a><span aria-hidden="true"> / </span><a href="pricing.html#terms">Terms</a></p>
      </div>
    </div>
  </footer>"""


def render(results: dict) -> str:
    p = Page(results)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Proof on public data · Racklore</title>
  <meta name="description" content="We replayed real line downtime from two public datasets through Racklore and compared our numbers with independent ones, including where we miss.">
  <meta name="theme-color" content="#1e1e1e">
  <link rel="icon" href="favicon.svg" type="image/svg+xml">
  <link rel="preload" href="fonts/inter-subset-wght.woff2" as="font" type="font/woff2" crossorigin>
  <link rel="stylesheet" href="styles.css">
  <link rel="stylesheet" href="proof.css">
</head>
<body>
  <!-- Generated by scripts/public_proof/run.py from docs/public-proof/results.json. Do not edit by hand. -->
  <a class="skip" href="#main">Skip to content</a>

{HEADER}

  <main id="main">
    <section class="section dark page-hero proof-hero" aria-labelledby="proof-title">
      <div class="wrap">
        <p class="kicker">How we test · Proof on public data</p>
        <h1 id="proof-title">We replayed real downtime through Racklore.</h1>
        <p class="section-lede">We have no customer data yet, so we took two public datasets of real line stops and
        ran them through the same import, database and rules a pilot uses. Below, each of our numbers sits next to an
        independent one, including where we miss. Read it as a check of our arithmetic and rules on data we did not
        write, not as a pilot result.</p>
      </div>
    </section>
{_impact(p)}
{_fix_first(p)}
{_backtest(p)}
{_checks(p)}
{_limits(p)}
  </main>

{FOOTER}
</body>
</html>
"""


def write(results: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(results), encoding="utf-8", newline="\n")
