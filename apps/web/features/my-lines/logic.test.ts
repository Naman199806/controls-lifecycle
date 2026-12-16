import { test } from "node:test";
import assert from "node:assert/strict";
import { actions, goalText, minutes, normalText, ownerText } from "./logic";
import { sample } from "./mock";

test("no data is said, never shown as zero", () => {
  assert.equal(minutes(null), "No data yet");
  assert.equal(minutes(0), "0 min");
  assert.equal(normalText(null), "Normal: not enough history yet");
  assert.equal(goalText(null), "No goal set");
});

test("actions open the existing flows; approve appears only when a change waits", () => {
  const [busy, , bare] = sample(3).lines;
  assert.deepEqual(actions(busy).map((a) => a.label), ["Tag stops", "Weekly review", "Approve change", "Start a ticket"]);
  assert.equal(actions(busy)[0].href, "/floor/stops?l=line-a1");
  assert.equal(actions(busy)[3].href, "/tickets/new?machine=mach-filler");
  assert.ok(!actions(bare).some((a) => a.label === "Approve change"));
});

test("the sample has 0, 1 and 3 lines, and a line without data has no numbers", () => {
  assert.equal(sample(0).lines.length, 0);
  assert.equal(sample(1).lines.length, 1);
  const bare = sample(3).lines[2];
  assert.equal(bare.has_data, false);
  assert.equal(bare.downtime, null);
  assert.equal(bare.connect?.href, "/lines/line-a3/data");
  assert.equal(ownerText(bare), "Casey Lund, Production");
  const scores = sample(3).lines.map((l) => l.score);
  assert.deepEqual(scores, [...scores].sort((a, b) => b - a));
});
