import assert from "node:assert/strict";
import { test } from "node:test";
import { translator } from "../../lib/i18n/all";
import { answerKey, carriedText, carrySections, pickList } from "./logic";
import type { Carry, CarryItem } from "./types";

const EN = translator("en");
const NOW = new Date("2026-12-23T22:00:00Z");
const got = (o: Partial<CarryItem["carried"]>) => ({ count: 4, unit: "shifts" as const, since: "2026-12-22", since_shift: "Night", text: "", ...o });

test("how long an item has been carried, in words", () => {
  assert.equal(carriedText(got({}), EN, "en", NOW), "open for 4 shifts, since Tuesday night");
  assert.equal(carriedText(got({ count: 1, since: "2026-12-23", since_shift: "Late" }), EN, "en", NOW), "open for 1 shift, since Wednesday, Late shift");
  assert.equal(carriedText(got({ unit: "days", count: 11, since: "2026-12-12", since_shift: null }), EN, "en", NOW), "open for 11 days, since 12 Dec");
  assert.equal(carriedText(got({ unit: "days", count: 0, since_shift: null }), EN, "en", NOW), "opened today");
  assert.equal(carriedText(got({ count: 0, since_shift: null }), EN, "en", NOW), "new, not yet through a shift");
  assert.match(carriedText(got({}), translator("es"), "es", NOW), /^abierto desde hace 4 turnos, desde el martes/);
});

test("nothing said is never shown as fixed", () => {
  assert.equal(EN(answerKey(null, false)), "Lasting or temporary: not said");
  assert.equal(EN(answerKey("temporary", false)), "Temporary repair");
  assert.equal(EN(answerKey("temporary", true)), "Temporary repair, since dealt with");
  assert.equal(EN(answerKey("lasting", false)), "Lasting fix");
});

const item = (ref: string, over: Partial<CarryItem> = {}): CarryItem => ({
  ref, kind: "incident", text: ref, href: "/x", safety: false, stops_line: false, carried: got({}), ...over,
});
const carry = (over: Partial<Carry> = {}): Carry => ({
  kind: "handover", handover_id: "h", line_id: "l", signed: false, recorded: true, can_edit: true,
  safety: { answered: false, none: false, items: [] }, picks: [], suggestions: [], rule: "r", temporary: [], open: [], repairs: [], text: "",
  ...over,
});

test("the first hour offers the suggestions first, then everything else once", () => {
  const c = carry({ open: [item("quiet"), item("stop", { stops_line: true })], suggestions: [{ ref: "stop", why: "stops" }],
    safety: { answered: false, none: false, items: [item("quiet")] } });
  assert.deepEqual(pickList(c).map((x) => [x.item.ref, x.why]), [["stop", "stops"], ["quiet", null]]);
});

test("the line screen reads safety first and never blank", () => {
  const blank = carrySections(carry(), EN, "en", NOW);
  assert.deepEqual(blank, [{ heading: "Safety", items: ["Not answered yet"] }]);
  const full = carrySections(carry({ safety: { answered: true, none: true, items: [] }, picks: [{ ref: "a", text: "Capper", who: "Sam" }],
    temporary: [item("r", { machine_name: "Filler", text: "Cable tie" })] }), EN, "en", NOW);
  assert.deepEqual(full.map((s) => s.heading), ["Safety", "First hour", "Temporary repairs"]);
  assert.deepEqual(full[0].items, ["None reported"]);
  assert.deepEqual(full[1].items, ["Capper (Sam)"]);
  assert.match(full[2].items[0], /^Filler: Cable tie, open for 4 shifts/);
});
