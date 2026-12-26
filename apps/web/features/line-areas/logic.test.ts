import assert from "node:assert/strict";
import { test } from "node:test";
import { chosen, pathWithArea, sinceDay, type AreaFilterData } from "./logic";

const ids = Array.from({ length: 14 }, (_, i) => `m${i}`);
const data: AreaFilterData = {
  offered: true, total: 14, since: "2026-12-01T10:00:00Z", my_area: null,
  areas: [{ id: "a1", name: "Filling", machine_ids: ids.slice(0, 5) }, { id: "a2", name: "Packing", machine_ids: ids.slice(5, 13) }],
  not_in_area: ["m13"],
};

test("whole line is the default; a link or my area picks one", () => {
  assert.equal(chosen(data, null), null);
  assert.equal(chosen(data, "a2")!.name, "Packing");
  assert.equal(chosen({ ...data, my_area: "a1" }, null)!.id, "a1");
  assert.equal(chosen({ ...data, my_area: "a1" }, "a2")!.id, "a2");
  assert.equal(chosen({ ...data, my_area: "a1" }, "all"), null);          // said so in the address
  assert.equal(chosen(data, "gone"), null);
  assert.equal(chosen({ ...data, offered: false }, "a1"), null);
});

test("the machines in no area stay findable, with rows that name no machine", () => {
  const rest = chosen(data, "none")!;
  assert.equal(rest.count, 1);
  assert.ok(rest.holds("m13") && rest.holds(null) && rest.holds("unknown") && !rest.holds("m1"));
  const packing = chosen(data, "a2")!;
  assert.ok(packing.holds("m6") && !packing.holds(null) && !packing.holds("m13"));
});

test("the address keeps the choice and everything else in it", () => {
  assert.equal(pathWithArea("/lines/x/work", "", "a1"), "/lines/x/work?area=a1");
  assert.equal(pathWithArea("/floor/stops", "?l=x&area=a1", "a2"), "/floor/stops?l=x&area=a2");
  assert.equal(pathWithArea("/lines/x", "?area=a1", null), "/lines/x");
});

test("since when is a day", () => {
  assert.equal(sinceDay("2026-12-01T10:00:00Z", "en-US"), "Dec 1, 2026");
  assert.equal(sinceDay(null, "en-US"), "");
});
