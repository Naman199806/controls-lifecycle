import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { ageLabel, dayStart, merge, pct, SECTION_ORDER, SECTION_TITLES, shown } from "./logic";
import { sampleSummary } from "./mock";

describe("machine card logic", () => {
  it("words the age of a section", () => {
    assert.equal(ageLabel(null), "age unknown");
    assert.equal(ageLabel(5), "just now");
    assert.equal(ageLabel(600), "10 min old");
    assert.equal(ageLabel(7200), "2 h old");
    assert.equal(ageLabel(86_400), "1 day old");
    assert.equal(ageLabel(3 * 86_400), "3 days old");
  });

  it("never turns a missing figure into zero", () => {
    assert.equal(pct(null), "no data");
    assert.equal(pct(0.714), "71%");
  });

  it("merges the slow sections into the first answer", () => {
    const first = sampleSummary("mach-filler", "Filler", "first");
    const later = sampleSummary("mach-filler", "Filler", "later");
    assert.equal(first.sections.losses, undefined);
    const all = merge(first, later);
    assert.ok(all.sections.losses && all.sections.identity);
    assert.deepEqual(all.later, []);
    assert.deepEqual([...shown(all)].sort(), [...SECTION_ORDER].sort());
    assert.ok(shown(all).every((k) => SECTION_TITLES[k]));
  });

  it("hides the stop and what to do while the machine runs, and only shows what was sent", () => {
    const s = sampleSummary("mach-press", "Cap press", "first");
    assert.equal(s.sections.stop?.active, false);
    assert.ok(!shown(s).includes("stop") && !shown(s).includes("what_to_do"));
    assert.deepEqual(shown({ ...s, sections: { identity: s.sections.identity } }), ["identity"]);
  });

  it("starts today at local midnight", () => {
    assert.equal(dayStart(new Date(2026, 11, 20, 15, 30)), new Date(2026, 11, 20).toISOString());
  });
});
