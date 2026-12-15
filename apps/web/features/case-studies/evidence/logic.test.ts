import { test } from "node:test";
import assert from "node:assert/strict";
import {
  MIN_TRUSTED_SHIFTS, annualisedAllowed, approve, buildResult, draftText, exportBlocker, fingerprint, makeStudy, periodPhrase,
  selectWindows, sendBlockers, textProblems,
} from "./logic";
import { sampleSources } from "./sample";
import type { EvidenceSource, ShiftRecord } from "./types";

const day = (n: number) => new Date(Date.UTC(2026, 8, 1 + n)).toISOString().slice(0, 10);
const shift = (i: number, o: Partial<ShiftRecord> = {}): ShiftRecord => ({
  id: `s${i}`, date: day(i), pattern: "Day", product: "A", trust: "trusted", reason_coverage_pct: 80, downtime_minutes: 60, stops: 3, oee_pct: 70, ...o,
});
const src = (shifts: ShiftRecord[], o: Partial<EvidenceSource> = {}): EvidenceSource => ({
  kind: "fix", id: "f1", title: "Re-aim sensor", plant_name: "Acme Foods", line_name: "Line A1", machine_name: "Filler 2",
  done_at: day(10), cost_per_minute: null, tickets: [], line_book_changes: [], shifts, ...o,
});
/** 10 shifts before the fix (day 0-9) and 10 after (day 10-19). */
const base = (after = 20, bef = 60) => [
  ...Array.from({ length: 10 }, (_, i) => shift(i, { downtime_minutes: bef })),
  ...Array.from({ length: 10 }, (_, i) => shift(10 + i, { downtime_minutes: after, oee_pct: 76 })),
];
const sel = (s: EvidenceSource) => { const r = selectWindows(s); assert.ok(r.ok); return r; };

test("needs at least 5 trusted shifts in each window, else refuses with the count", () => {
  assert.equal(MIN_TRUSTED_SHIFTS, 5);
  const few = [...Array.from({ length: 4 }, (_, i) => shift(i)), ...Array.from({ length: 8 }, (_, i) => shift(10 + i))];
  const r = selectWindows(src(few));
  assert.equal(r.ok, false);
  assert.match((r as { refusals: string[] }).refusals[0], /before.*4 of the 5 trusted shifts/i);
  assert.equal(selectWindows(src(base())).ok, true);
});

test("shifts with data that is not trusted never count, and are reported", () => {
  const s = base();
  for (let i = 0; i < 6; i++) s[i] = { ...s[i], trust: i % 2 ? "check" : "not_enough_data" };
  const r = selectWindows(src(s));
  assert.equal(r.ok, false);
  assert.match((r as { refusals: string[] }).refusals.join(" "), /4 of the 5 trusted shifts/);
  assert.match((r as { refusals: string[] }).refusals.join(" "), /6 .*not trusted/);
});

test("both windows use the same number of shifts, nearest to the fix", () => {
  const s = [...Array.from({ length: 30 }, (_, i) => shift(i - 20)), ...Array.from({ length: 8 }, (_, i) => shift(10 + i))];
  const r = sel(src(s));
  assert.equal(r.before.shifts.length, 8);
  assert.equal(r.after.shifts.length, 8);
  assert.equal(r.before.end, day(9));
  assert.equal(r.after.start, day(10));
});

test("same shift pattern: the pattern with the most comparable trusted shifts wins, others are left out", () => {
  const night = base().map((s, i) => ({ ...s, id: `n${i}`, pattern: "Night", downtime_minutes: 999 }));
  const day8 = base().slice(2, 18); // 8 + 8
  const r = sel(src([...night.slice(0, 20), ...day8.map((s) => ({ ...s, id: `d${s.id}` }))]));
  assert.equal(r.pattern, "Night"); // 10 + 10 beats 8 + 8
  assert.ok(r.before.shifts.every((s) => s.pattern === "Night"));
});

test("same product where possible; falls back to all products and says so", () => {
  const s = base();
  s.forEach((x, i) => { if (i >= 10) x.product = "B"; }); // product changed after the fix
  const r1 = sel(src(s));
  assert.equal(r1.product_matched, false);
  const t = base();
  t.forEach((x, i) => { if (i % 5 === 4) x.product = "B"; }); // 8 + 8 of product A
  const r2 = sel(src(t));
  assert.equal(r2.product_matched, true);
  assert.equal(r2.product, "A");
  assert.equal(r2.before.shifts.length, 8);
});

test("the maths: minutes recovered, OEE change in points, windows and trust counts", () => {
  const r = buildResult(src(base(20, 60)), sel(src(base(20, 60))));
  assert.equal(r.before.minutes, 600);
  assert.equal(r.after.minutes, 200);
  assert.equal(r.recovered_minutes, 400);
  const mins = r.metrics.find((m) => m.key === "minutes_lost")!;
  assert.deepEqual([mins.before, mins.after, mins.value], [600, 200, -400]);
  const oee = r.metrics.find((m) => m.key === "oee_change")!;
  assert.equal(oee.value, 6);
  assert.equal(oee.window?.start, day(10));
  assert.equal(oee.before_window?.end, day(9));
});

test("no OEE metric unless every shift in both windows has one", () => {
  const s = base();
  s[3] = { ...s[3], oee_pct: null };
  assert.equal(buildResult(src(s), sel(src(s))).metrics.some((m) => m.key === "oee_change"), false);
});

test("cost only when the plant set a cost per minute, and only for minutes actually recovered", () => {
  const none = buildResult(src(base()), sel(src(base())));
  assert.equal(none.metrics.some((m) => m.key === "cost_recovered"), false);
  const priced = src(base(), { cost_per_minute: 12.5 });
  const c = buildResult(priced, sel(priced)).metrics.find((m) => m.key === "cost_recovered")!;
  assert.equal(c.value, 5000);
  const worse = src(base(100, 60), { cost_per_minute: 12.5 }); // it got worse
  assert.equal(buildResult(worse, sel(worse)).metrics.some((m) => m.key === "cost_recovered"), false);
});

test("never extrapolate: weeks are what was measured, per-year only with 12 months", () => {
  assert.equal(periodPhrase(42), "over 6 weeks");
  assert.equal(periodPhrase(10), "over 10 days");
  assert.equal(periodPhrase(1), "over 1 day");
  assert.equal(annualisedAllowed(364), false);
  assert.equal(annualisedAllowed(365), true);
  assert.deepEqual(textProblems("We recovered 400 minutes, about 5,000 minutes per year", 42).length, 1);
  assert.deepEqual(textProblems("Recovered 400 minutes over 6 weeks", 42), []);
  assert.deepEqual(textProblems("Saves about 5 hours per year", 400), []);
  assert.equal(textProblems("a yearly saving", 42).length, 1);
});

test("drafted words use only measured numbers", () => {
  const s = src(base(), { cost_per_minute: 12.5 });
  const r = buildResult(s, sel(s));
  const t = draftText(r);
  assert.match(t.title, /over 10 days/);
  const st = makeStudy(s, r, { id: "x", now: "2027-01-01T00:00:00Z", approverName: "Pat" });
  assert.deepEqual(sendBlockers(st), []);
  assert.match(sendBlockers({ ...st, summary: st.summary + " That is 99 more." })[0], /99/);
});

test("anonymised studies cannot name the plant, line or machine", () => {
  const s = src(base());
  const st = makeStudy(s, buildResult(s, sel(s)), { id: "x", now: "2027-01-01T00:00:00Z", approverName: "Pat" });
  assert.match(sendBlockers({ ...st, summary: "Filler 2 at Acme Foods is faster." }).join(" "), /Acme Foods|Filler 2/);
  assert.deepEqual(sendBlockers({ ...st, anonymised: false, summary: "The filler at Acme Foods is faster.", plant_name: "Acme Foods" }), []);
  assert.match(sendBlockers({ ...st, anon_label: "Acme Foods plant" }).join(" "), /Acme Foods/);
});

test("send needs a named approver and a plant name when not anonymised", () => {
  const s = src(base());
  const st = makeStudy(s, buildResult(s, sel(s)), { id: "x", now: "2027-01-01T00:00:00Z", approverName: "" });
  assert.match(sendBlockers(st).join(" "), /approver/i);
  assert.match(sendBlockers({ ...st, approver_name: "Pat", anonymised: false, plant_name: "" }).join(" "), /name/i);
});

test("only the named approver can approve, and the approval is for these exact words and numbers", () => {
  const s = src(base());
  const st = { ...makeStudy(s, buildResult(s, sel(s)), { id: "x", now: "2027-01-01T00:00:00Z", approverName: "Pat Lee" }), status: "awaiting_approval" as const };
  assert.throws(() => approve(st, { name: "Sam Roe", role: "Plant manager", plantName: false, logo: false }, "2027-01-02T00:00:00Z"), /Pat Lee/);
  assert.throws(() => approve(st, { name: "pat lee", role: " ", plantName: false, logo: false }, "2027-01-02T00:00:00Z"), /role/i);
  const ok = approve(st, { name: " pat  lee ", role: "Plant manager", plantName: false, logo: false }, "2027-01-02T00:00:00Z");
  assert.equal(ok.status, "approved");
  assert.equal(exportBlocker(ok), null);
  // any change after approval voids it
  assert.match(exportBlocker({ ...ok, title: ok.title + "!" })!, /changed/i);
  assert.match(exportBlocker({ ...ok, result: { ...ok.result, recovered_minutes: 401 } })!, /changed/i);
  assert.match(exportBlocker(st)!, /approved/i);
});

test("a named plant needs explicit approval of the name; a logo only with its own approval", () => {
  const s = src(base());
  const base0 = makeStudy(s, buildResult(s, sel(s)), { id: "x", now: "2027-01-01T00:00:00Z", approverName: "Pat Lee" });
  const named = { ...base0, status: "awaiting_approval" as const, anonymised: false, plant_name: "Acme Foods", logo: { name: "logo.png", data_url: "data:image/png;base64,AA==" } };
  assert.throws(() => approve(named, { name: "Pat Lee", role: "Manager", plantName: false, logo: true }, "2027-01-02T00:00:00Z"), /name/i);
  const noLogo = approve(named, { name: "Pat Lee", role: "Manager", plantName: true, logo: false }, "2027-01-02T00:00:00Z");
  assert.equal(noLogo.approval?.logo_approved, false);
});

test("the fingerprint changes with words, numbers, naming and logo", () => {
  const s = src(base());
  const st = makeStudy(s, buildResult(s, sel(s)), { id: "x", now: "2027-01-01T00:00:00Z", approverName: "Pat" });
  const f = fingerprint(st);
  assert.equal(fingerprint({ ...st }), f);
  for (const change of [{ title: "x" }, { summary: "y" }, { anonymised: false }, { logo: { name: "a", data_url: "d" } }]) assert.notEqual(fingerprint({ ...st, ...change }), f);
});

test("sample sources: one builds, the others refuse", () => {
  const all = sampleSources();
  const results = all.map((s) => selectWindows(s).ok);
  assert.ok(results.includes(true));
  assert.ok(results.includes(false));
});
