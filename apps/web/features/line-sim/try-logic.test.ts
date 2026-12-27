import assert from "node:assert/strict";
import { test } from "node:test";
import { translator } from "../../lib/i18n/all";
import { tryHref } from "./entry-link";
import { DEMO_TRIES } from "./try-demo";
import { KINDS, basisText, changeWords, checkText, holderText, measuredText, noteText, parseAmount, points, sentence } from "./try-logic";
import type { ProjectEstimate, TryOut } from "./try-types";

const en = translator("en");
const es = translator("es");
const ready = DEMO_TRIES.find((t) => t.estimate)!;
const short = DEMO_TRIES.find((t) => !t.ready)!;
const with_ = (verdict: "gain" | "unclear" | "none" | "loss"): TryOut =>
  ({ ...ready, estimate: { ...ready.estimate!, verdict, oee_points: { p10: -0.4, p50: 1, p90: 2.04 } } });

test("the way in carries the machine and its stop", () => {
  assert.equal(tryHref("l 1", "m1", "Cap jam"), "/lines/l%201/simulate?machine=m1&reason=Cap+jam");
  assert.equal(tryHref("l1"), "/lines/l1/simulate");
});

test("an amount is a whole number in range", () => {
  assert.equal(parseAmount("fewer_stops", "50"), 50);
  assert.equal(parseAmount("fewer_stops", "101"), null);
  assert.equal(parseAmount("more_buffer", "101"), 101);
  assert.equal(parseAmount("more_buffer", "1.5"), null);
  assert.equal(parseAmount("shorter_stop", " "), null);
});

test("the answer is one sentence with its range, in both languages", () => {
  for (const [locale, t] of [["en", en], ["es", es]] as const) {
    for (const v of ["gain", "unclear", "none", "loss"] as const) {
      const s = sentence(locale, t, with_(v))!;
      assert.ok(s.includes("-0.4") && s.includes("+2.0"), s);
      assert.ok(!/\{|try_change/.test(s), s);
    }
  }
  assert.equal(points("en", en, { p10: 1.01, p90: 1.02 }), "+1.0");
});

test("too little data: no sentence, and what is missing is said", () => {
  assert.equal(sentence("en", en, short), null);
  assert.ok(short.missing.length > 0);
  for (const n of short.missing) assert.ok(!/\{|try_change/.test(noteText("es", es, "missing", n)));
});

test("every sample try words its choice, basis, assumptions and check", () => {
  assert.ok(KINDS.every((k) => DEMO_TRIES.some((t) => t.kind === k)));
  for (const a of DEMO_TRIES) {
    for (const s of [changeWords(es, a), ...basisText("es", es, a), ...a.assumed.map((n) => noteText("es", es, "assumed", n)),
      checkText("es", es, a)?.text ?? "", holderText(es, a) ?? ""]) assert.ok(!/\{|try_change/.test(s), s);
  }
  assert.deepEqual(basisText("en", en, { ...ready, basis: { ...ready.basis, first_day: null } }), ["No readings in the window."]);
});

test("which machine holds the line, and when more work stops paying", () => {
  const me = { key: ready.station_key, name: ready.station_name }, other = { key: "x", name: "Labeller" };
  const h = (holds_now: typeof me | null, holds_next: typeof me | null) => holderText(en, { ...ready, holds_now, holds_next });
  assert.match(h(me, other)!, /After that, Labeller.*stops paying/);
  assert.match(h(other, other)!, /Labeller holds the line back now, not/);
  assert.match(h(me, null)!, /would still be/);
  assert.equal(h(null, null), null);
});

test("the measured side", () => {
  const e = { measured: null } as ProjectEstimate;
  assert.match(measuredText("en", en, e), /Not measured yet/);
  const m = { label: "worse", delta_points: -1.5, reason: null, before_start: "2026-10-01", before_end: "2026-10-31",
    after_start: "2026-11-01", after_end: "2026-12-01" };
  assert.match(measuredText("en", en, { ...e, measured: m }), /^-1\.5 OEE points/);
  assert.match(measuredText("en", en, { ...e, measured: { ...m, delta_points: null, reason: "Too few days" } }), /Too few days/);
});
