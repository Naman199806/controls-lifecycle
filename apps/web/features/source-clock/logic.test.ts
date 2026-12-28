import assert from "node:assert/strict";
import { test } from "node:test";
import { translator } from "../../lib/i18n/all";
import { orderInDoubt } from "../line-map/state";
import { amount, machineOffsets, outgrown, pcClock, statusText, warning } from "./logic";
import type { Clock } from "./types";

const t = translator("en");
const date = (iso: string) => iso.slice(0, 10);
const clock = (over: Partial<Clock> = {}): Clock => ({
  connection_id: "c1", line_id: "l1", label: "Filler PLC", verdict: "behind", offset_s: 420, reason: null, hint: null,
  measured_at: null, machines: [{ id: "m1", name: "Filler" }], correction: null, residual_s: 420, ...over,
});
const fix = { seconds: 420, from_ts: "2026-03-02T00:00:00Z", until_ts: null, accepted_at: "2026-03-03T00:00:00Z" };

test("sizes are said in round words", () => {
  assert.equal(amount(40, t), "40 s");
  assert.equal(amount(-421, t), "7 minutes");
  assert.equal(amount(3600, t), "1 hour");
  assert.equal(amount(3900, t), "1 hour 5 minutes");
});

test("a clock behind says so, with what to do at the plant", () => {
  const said = warning(clock(), t, date);
  assert.match(said[0], /behind by about 7 minutes/);
  assert.match(said[1], /NTP.*never sets a clock/);
  assert.match(warning(clock({ verdict: "jumping", offset_s: -3600, hint: "zone_or_dst" }), t, date).join(" "),
    /keeps changing \(about 1 hour ahead now\).*time zone/);
});

test("a right clock and one that cannot be told warn about nothing", () => {
  assert.deepEqual(warning(clock({ verdict: "ok", offset_s: 1, residual_s: 1 }), t, date), []);
  const unknown = clock({ verdict: "cannot_tell", offset_s: null, residual_s: null, reason: "older_collector" });
  assert.deepEqual(warning(unknown, t, date), []);
  assert.match(statusText(unknown, t), /cannot tell.*Update the collector/);
  assert.doesNotMatch(statusText(unknown, t), /in step/);
});

test("a correction is shown on the numbers, and says when it no longer fits", () => {
  const corrected = clock({ correction: fix, residual_s: 0 });
  assert.match(warning(corrected, t, date).join(" "), /corrected: 7 minutes later.*keep their numbers/);
  assert.equal(outgrown(corrected), false);
  const set = clock({ verdict: "ok", offset_s: 1, correction: fix, residual_s: -419 });
  assert.equal(outgrown(set), true);
  assert.match(warning(set, t, date).join(" "), /no longer matches/);
});

test("order is not certain only when the clocks differ by more than the gap", () => {
  const off = machineOffsets([clock()]);
  const starts = new Map([["m1", 0], ["m2", 300_000]]);
  assert.deepEqual(orderInDoubt(starts, off), { first: "m1", other: "m2", by: 420 });
  assert.equal(orderInDoubt(new Map([["m1", 0], ["m2", 600_000]]), off), null);
  assert.equal(orderInDoubt(starts, machineOffsets([clock({ correction: fix, residual_s: 0 })])), null);
  assert.equal(orderInDoubt(starts, new Map()), null);
});

test("the collector PC's clock has one wording", () => {
  assert.equal(pcClock(null, t), "This PC's clock: cannot tell.");
  assert.equal(pcClock(1, t), "This PC's clock is right (within 2 s).");
  assert.match(pcClock(420, t), /behind by 7 minutes/);
  assert.match(pcClock(-420, t), /ahead by 7 minutes/);
});
