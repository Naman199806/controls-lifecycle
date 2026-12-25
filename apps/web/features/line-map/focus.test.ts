/** Brief 340: areas, who needs help first, which machines are labelled, labels that never cover each other, and the
 *  place in the address. Synthetic sample data. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { flowOrder, resolveAreas, suggestAreas } from "./areas";
import { attention, labelled, nextProblem, placeHref, placeLabels, readPlace, summarise, type LabelItem } from "./focus";
import { sampleLayout, sampleMachines } from "./mock";
import type { MapState } from "./state";

const ids = (n: number) => sampleMachines(n).map((m) => m.id);

test("flow order follows the product links, also through conveyor items and against the drawing's left to right", () => {
  const layout = sampleLayout(sampleMachines(23)); // rows of ten that snake back
  assert.deepEqual(flowOrder(layout), ids(23));
  // The same line drawn with a conveyor item between two machines, linked machine - conveyor - machine.
  const [a, b] = [`item-sample-1`, `item-sample-2`];
  const via = { ...layout, links: [{ ...layout.links[0], to_item: "conveyor-0" }, { ...layout.links[0], id: "x", from_item: "conveyor-0", to_item: b }, ...layout.links.slice(1)] };
  assert.equal(via.links[0].from_item, a);
  assert.deepEqual(flowOrder(via), ids(23));
});

test("flow order: with no links it falls back to where the machines stand, and a loop still ends", () => {
  const layout = sampleLayout(sampleMachines(4));
  assert.deepEqual(flowOrder({ ...layout, links: [] }), ids(4));
  const loop = { ...layout, links: [...layout.links, { ...layout.links[0], id: "back", from_item: "item-sample-4", to_item: "item-sample-1" }] };
  assert.deepEqual([...flowOrder(loop)].sort(), [...ids(4)].sort());
});

test("areas: none up to 12 machines; a longer line is cut into runs of about ten, in flow order, the same every time", () => {
  for (const n of [3, 12]) assert.deepEqual(suggestAreas(sampleLayout(sampleMachines(n))), []);
  for (const [n, count] of [[13, 2], [60, 6], [200, 20]]) {
    const layout = sampleLayout(sampleMachines(n));
    const areas = suggestAreas(layout);
    assert.equal(areas.length, count, `${n} machines`);
    assert.deepEqual(areas.flatMap((a) => a.machine_ids), ids(n));
    for (const a of areas) assert.ok(a.machine_ids.length >= 4 && a.machine_ids.length <= 16, `${n}: ${a.machine_ids.length}`);
    assert.deepEqual(suggestAreas(layout), areas);
    assert.deepEqual(areas.map((a) => a.name), areas.map((_, i) => `Area ${i + 1}`));
  }
});

test("areas: a cut goes to a break in the flow or a long gap near the even share", () => {
  const layout = sampleLayout(sampleMachines(20));
  const cut = { ...layout, links: layout.links.filter((l) => l.from_item !== "item-sample-8") };
  assert.equal(suggestAreas(cut)[0].machine_ids.length, 8);
});

test("saved areas: new machines join their neighbour's area, removed ones and empty areas drop out", () => {
  const order = ids(14);
  const saved = [
    { id: "b", name: "Capping", machine_ids: [order[9], order[8], "gone"] },
    { id: "a", name: "Filling", machine_ids: order.slice(1, 7) },
    { id: "c", name: "Empty", machine_ids: ["gone-too"] },
  ];
  const out = resolveAreas(order, saved);
  assert.deepEqual(out.map((a) => a.name), ["Filling", "Capping"]);
  assert.deepEqual(out[0].machine_ids, order.slice(0, 8)); // the first joins the next, the eighth the one before
  assert.deepEqual(out[1].machine_ids, order.slice(8));
  assert.deepEqual(resolveAreas(ids(12), saved), []);
  assert.deepEqual(resolveAreas(order, []), []);
});

const states = (over: Record<string, MapState>, n = 6) => new Map(ids(n).map((id) => [id, over[id] ?? "running"] as const));
const since = (minutes: Record<string, number>) => new Map(Object.entries(minutes).map(([id, m]) => [id, new Date(1e9 - m * 60_000).toISOString()]));

test("who needs someone: stopped and faulted only, longest first; next goes round", () => {
  const s = states({ "sample-2": "stopped", "sample-5": "faulted", "sample-3": "starved", "sample-4": "nodata" });
  const list = attention(ids(6), s, since({ "sample-2": 3, "sample-5": 14 }));
  assert.deepEqual(list, ["sample-5", "sample-2"]);
  assert.equal(nextProblem(list, null), "sample-5");
  assert.equal(nextProblem(list, "sample-5"), "sample-2");
  assert.equal(nextProblem(list, "sample-2"), "sample-5");
  assert.equal(nextProblem(list, "sample-1"), "sample-5");
  assert.equal(nextProblem([], null), null);
});

test("counts: no data is counted on its own and never as running", () => {
  const all = summarise(ids(6), states({ "sample-1": "stopped", "sample-2": "blocked", "sample-3": "nodata" }));
  assert.deepEqual([all.stopped, all.waiting, all.nodata, all.running], [1, 1, 1, 3]);
  assert.equal(all.text, "1 stopped, 1 waiting, 1 no data");
  assert.equal(summarise(ids(6), states({ "sample-3": "nodata" })).text, "5 running, 1 no data");
  assert.equal(summarise(ids(6), states({})).text, "All 6 running");
  assert.equal(summarise(ids(1), new Map()).text, "1 no data");
});

test("labels: whole line shows stopped and the constraint; a phone only stopped; an area its machines, in order", () => {
  const s = states({ "sample-2": "stopped", "sample-3": "starved" }, 14);
  const base = { order: ids(14), states: s, constraintId: "sample-4", areaIds: null, selected: null, phone: false, areas: true };
  const whole = labelled(base);
  assert.deepEqual([...whole.keys()], ["sample-2", "sample-4"]);
  assert.ok(whole.get("sample-2")! < whole.get("sample-4")!);
  assert.deepEqual([...labelled({ ...base, phone: true }).keys()], ["sample-2"]);
  const area = labelled({ ...base, areaIds: ids(5) });
  assert.deepEqual([...area.keys()].sort(), ids(5));
  const rank = [...area].sort((a, b) => a[1] - b[1]).map(([id]) => id);
  assert.deepEqual(rank.slice(0, 3), ["sample-2", "sample-4", "sample-3"]); // stopped, holding back, waiting, others
  assert.equal(labelled({ ...base, areas: false }).size, 14);
  const picked = labelled({ ...base, areaIds: ids(5), selected: "sample-5" });
  assert.ok(picked.get("sample-5")! < picked.get("sample-2")!);
});

const overlapping = (boxes: { left: number; top: number; w: number; h: number }[]) =>
  boxes.some((a, i) => boxes.slice(i + 1).some((b) => a.left < b.left + b.w && b.left < a.left + a.w && a.top < b.top + b.h && b.top < a.top + a.h));

test("labels never cover each other: the more urgent keeps its place, what does not fit is left out", () => {
  const item = (key: string, x: number, y: number, priority: number): LabelItem => ({ key, x, y, w: 100, h: 40, priority });
  const two = placeLabels([item("later", 200, 200, 4), item("stop", 200, 200, 0)], { width: 400, height: 400 });
  assert.deepEqual(two.get("stop"), { left: 150, top: 160 });
  assert.notDeepEqual(two.get("later"), two.get("stop"));
  const crowd = Array.from({ length: 200 }, (_, i) => item(`m${i}`, (i % 20) * 19, 40 + (i % 9) * 11, i % 4));
  const placed = placeLabels(crowd, { width: 390, height: 350 }, [{ left: 0, top: 0, w: 120, h: 50 }]);
  assert.ok(placed.size > 3 && placed.size < 200);
  const boxes = [...placed.values()].map((p) => ({ ...p, w: 100, h: 40 }));
  assert.equal(overlapping([...boxes, { left: 0, top: 0, w: 120, h: 50 }]), false);
  assert.ok(boxes.every((b) => b.left >= 0 && b.top >= 0 && b.left + b.w <= 390 && b.top + b.h <= 350));
  assert.ok([...placed.keys()].some((k) => crowd.find((c) => c.key === k)!.priority === 0));
  assert.equal(placeLabels([item("far", 900, 900, 0)], { width: 400, height: 400 }).size, 0);
});

test("the place is in the address, beside what was already there", () => {
  assert.deepEqual(readPlace(new URLSearchParams("")), { area: null, machine: null });
  assert.deepEqual(readPlace(new URLSearchParams("area=a2&machine=m1&sample=60")), { area: "a2", machine: "m1" });
  assert.equal(placeHref("/lines/l/3d", "sample=60", { area: "a2", machine: null }), "/lines/l/3d?sample=60&area=a2");
  assert.equal(placeHref("/lines/l/3d", "area=a2&machine=m1", { area: null, machine: null }), "/lines/l/3d");
});
