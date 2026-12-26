import assert from "node:assert/strict";
import { test } from "node:test";
import {
  addBelt, attachBelts, attachOffers, band, beltItems, beltLength, beltOf, cornerHandles, dragCorner, followBelts, isSimple,
  joinAt, joinOffers, reverseBelt, setBelt, suggestBuffer,
} from "./belts";
import { suggestAreas, flowOrder } from "../line-map/areas";
import { sampleLayout, sampleMachines } from "../line-map/mock";
import { addShape, bounds, drawingFrom, emptyDrawing, placeMachine, removeItem, removeLink, rotateItem, updateLink } from "./logic";
import { shiftItems } from "./arrange";
import { sampleDrawing } from "./mock";
import { crosses, routeBelt } from "./route";
import samplePlant from "./fixtures/sample-plant-layout.json" with { type: "json" };
import type { Drawing, Layout, Point } from "./types";

let n = 0;
const id = () => `00000000-0000-4000-8000-${String(++n).padStart(12, "0")}`;

/** Sample machines, 2 m square, at the given corners. */
function floor(at: Point[], width = 60_000, depth = 24_000): { d: Drawing; ids: string[] } {
  let d = emptyDrawing(width, depth);
  at.forEach((p, i) => { d = placeMachine(d, id(), { id: `m${i}`, name: `Sample machine ${i + 1}` }, p); });
  return { d, ids: d.items.map((i) => i.id) };
}
const item = (d: Drawing, itemId: string) => d.items.find((i) => i.id === itemId)!;
const belt = (d: Drawing, from: string, to: string) => d.links.find((l) => l.from_item === from && l.to_item === to)!;
const square = (path: number[][]) => path.slice(1).every((p, i) => Math.abs(p[0] - path[i][0]) < 1 || Math.abs(p[1] - path[i][1]) < 1);
/** No run of the belt passes through a machine other than its own two. */
function clear(d: Drawing) {
  for (const l of d.links.filter((x) => x.belt)) {
    for (const m of d.items.filter((i) => i.kind === "machine" && i.id !== l.from_item && i.id !== l.to_item)) {
      l.path.slice(1).forEach((p, i) => assert.ok(!crosses(l.path[i] as Point, p as Point, bounds(m.footprint as Point[]), 0), `a belt runs through ${m.label}`));
    }
    assert.ok(isSimple(item(d, l.belt!.item_id).footprint as Point[]), "the server would take the footprint");
    assert.ok(square(l.path), "square corners");
  }
}

test("pulling from one machine to another makes the belt and the flow link in one step", () => {
  const { d, ids: [a, b] } = floor([[2000, 4000], [8000, 4000]]);
  const next = addBelt(d, a, b, id);
  const l = belt(next, a, b);
  assert.equal(l.kind, "product");
  assert.equal(item(next, l.belt!.item_id).label, "Conveyor 1");
  assert.equal(item(next, l.belt!.item_id).kind, "conveyor");
  assert.deepEqual(l.path, [[4000, 5000], [8000, 5000]]);
  assert.deepEqual(bounds(item(next, l.belt!.item_id).footprint as Point[]), { x: 4000, y: 4750, w: 4000, d: 500 });
  assert.equal(addBelt(next, a, b, id), next, "pulling it again changes nothing");
});

test("a link that was there without a belt gets one and keeps its settings", () => {
  const { d, ids: [a, b] } = floor([[2000, 4000], [8000, 4000]]);
  const had: Drawing = { ...d, links: [{ id: "old", from_item: a, to_item: b, kind: "scrap", buffer_units: 12, path: [] }] };
  const l = belt(addBelt(had, a, b, id), a, b);
  assert.deepEqual([l.id, l.kind, l.buffer_units, !!l.belt], ["old", "scrap", 12, true]);
});

test("a belt follows its machines when they move or turn", () => {
  const { d, ids: [a, b] } = floor([[2000, 4000], [8000, 4000]]);
  const made = addBelt(d, a, b, id);
  const moved = followBelts(made, shiftItems(made, [b], 3000, 5000));
  const l = belt(moved, a, b);
  assert.ok(l.path.length >= 3 && square(l.path), `square corners when it cannot go straight: ${JSON.stringify(l.path)}`);
  assert.deepEqual(bounds(item(moved, l.belt!.item_id).footprint as Point[]).x >= 2000, true);
  const [end] = l.path.slice(-1);
  const box = bounds(item(moved, b).footprint as Point[]);
  assert.ok(end[0] >= box.x && end[0] <= box.x + box.w && end[1] >= box.y && end[1] <= box.y + box.d, "it still ends at the machine");
  clear(moved);
  const turned = followBelts(moved, rotateItem(moved, b, 90));
  clear(turned);
});

test("a belt goes straight when it can, else around the machine in the way", () => {
  const { d, ids: [a, b] } = floor([[2000, 4000], [14_000, 4000], [8000, 12_000]]);
  const made = addBelt(d, a, b, id);
  assert.equal(belt(made, a, b).path.length, 2);
  const blocked = followBelts(made, shiftItems(made, [made.items[2].id], 0, -8000));
  assert.ok(belt(blocked, a, b).path.length > 2);
  clear(blocked);
  const back = followBelts(blocked, shiftItems(blocked, [made.items[2].id], 0, 8000));
  assert.equal(belt(back, a, b).path.length, 2, "straight again once the way is clear");
});

test("a dragged corner is kept when a machine moves, and travels with the belt", () => {
  const { d, ids: [a, b] } = floor([[2000, 4000], [14_000, 4000]]);
  const made = addBelt(d, a, b, id);
  const l = belt(made, a, b);
  const [handle] = cornerHandles(l);
  const bent = dragCorner(made, l.id, handle, [8000, 9000], 100);
  assert.deepEqual(belt(bent, a, b).belt!.corners, [[8000, 9000]]);
  const through = (x: Drawing) => belt(x, a, b).path.slice(1).some((p, i) => crosses(belt(x, a, b).path[i] as Point, p as Point, { x: 7990, y: 8990, w: 20, d: 20 }, 0));
  assert.ok(through(bent));
  clear(bent);
  const moved = followBelts(bent, shiftItems(bent, [b], 0, 3000));
  assert.ok(through(moved), "kept");
  const both = followBelts(bent, shiftItems(bent, [a, b], 1000, 500));
  assert.deepEqual(belt(both, a, b).belt!.corners, [[9000, 9500]]);
  assert.equal(belt(setBelt(bent, l.id, { corners: [] }), a, b).path.length, 2, "straightened");
});

test("splits, merges, side by side, a loop back for rework and a scrap branch", () => {
  const { d, ids: [a, b, c, e, f] } = floor([[2000, 8000], [8000, 4000], [8000, 12_000], [14_000, 8000], [20_000, 8000]]);
  let x = d;
  for (const [from, to] of [[a, b], [a, c], [b, e], [c, e], [e, f], [f, e]]) x = addBelt(x, from, to, id);
  assert.equal(x.links.length, 6);
  clear(x);
  const [on, back] = [belt(x, e, f), belt(x, f, e)];
  assert.ok(back.path.length > 2, "the way back goes round, not on top of the way there");
  assert.notDeepEqual(item(x, on.belt!.item_id).footprint, item(x, back.belt!.item_id).footprint);
  x = addBelt(x, e, b, id);
  x = updateLink(x, belt(x, e, b).id, { kind: "scrap" });
  assert.equal(belt(x, e, b).kind, "scrap");
  clear(x);
});

test("reversing a belt reverses the link", () => {
  const { d, ids: [a, b] } = floor([[2000, 4000], [8000, 4000]]);
  const made = addBelt(d, a, b, id);
  const l = belt(made, a, b);
  const back = reverseBelt(made, l.id);
  assert.deepEqual(belt(back, b, a).path, [[8000, 5000], [4000, 5000]]);
  assert.equal(belt(back, b, a).belt!.item_id, l.belt!.item_id);
});

test("removing a belt or its link removes both; removing a machine takes its belts", () => {
  const { d, ids: [a, b] } = floor([[2000, 4000], [8000, 4000]]);
  const made = addBelt(d, a, b, id), l = belt(made, a, b);
  for (const gone of [removeLink(made, l.id), removeItem(made, l.belt!.item_id), removeItem(made, a)]) {
    assert.equal(gone.links.length, 0);
    assert.equal(gone.items.filter((i) => i.kind === "conveyor").length, 0);
  }
});

test("a machine dropped on a belt joins the line: the belt splits, the buffer goes with the far half, room is made if there is any", () => {
  const { d, ids: [a, b, c] } = floor([[2000, 4000], [6000, 4000], [12_000, 4000]]);
  let x = addBelt(addBelt(d, a, b, id), b, c, id);
  x = updateLink(x, belt(x, a, b).id, { buffer_units: 40 });
  x = placeMachine(x, id(), { id: "new", name: "Sample checkweigher" }, [4000, 4200]);
  const m = x.items.at(-1)!.id;
  const joined = joinAt(x, m, id);
  assert.equal(belt(joined, a, b), undefined);
  assert.equal(belt(joined, a, m).buffer_units, null);
  assert.equal(belt(joined, m, b).buffer_units, 40);
  assert.ok(belt(joined, a, m).belt && belt(joined, m, b).belt);
  const at = (i: string) => bounds(item(joined, i).footprint as Point[]);
  assert.equal(at(m).y, 4000, "on the line");
  assert.ok(at(m).x >= 4600 && at(b).x >= at(m).x + 2600, "neighbours made room");
  assert.equal(at(c).x - at(b).x, 6000, "and those after them stepped along with them");
  assert.equal(at(a).x, 2000);
  clear(joined);
});

test("no room on the floor: the machine joins and the neighbours stay where they are", () => {
  const { d, ids: [a, b] } = floor([[2000, 4000], [5000, 4000]], 7000, 12_000);
  let x = addBelt(d, a, b, id);
  x = placeMachine(x, id(), { id: "new", name: "Sample checkweigher" }, [3500, 4000]);
  const m = x.items.at(-1)!.id;
  const joined = joinAt(x, m, id);
  assert.ok(belt(joined, a, m) && belt(joined, m, b));
  assert.equal(bounds(item(joined, b).footprint as Point[]).x, 5000);
});

test("a machine that already has links, or stands clear of every belt, joins nothing", () => {
  const { d, ids: [a, b, c] } = floor([[2000, 4000], [8000, 4000], [2000, 12_000]]);
  const x = addBelt(d, a, b, id);
  assert.equal(joinAt(x, c, id), x);
  assert.equal(joinAt(x, b, id), x);
});

test("removing a machine offers to join its neighbours", () => {
  const { d, ids: [a, b, c] } = floor([[2000, 4000], [8000, 4000], [14_000, 4000]]);
  const x = addBelt(addBelt(d, a, b, id), b, c, id);
  const gone = removeItem(x, b);
  assert.deepEqual(joinOffers(x, gone), [{ from: a, to: c }]);
  assert.deepEqual(joinOffers(x, removeItem(x, c)), []);
});

test("length times density suggests the buffer", () => {
  assert.equal(beltLength([[0, 0], [3000, 0], [3000, 1000]]), 4000);
  assert.equal(suggestBuffer(4000, 2), 8);
  assert.equal(suggestBuffer(100, 0), 0);
});

test("the band is a shape the server accepts, however short or bent the route", () => {
  for (const path of [[[0, 0], [0, 0]], [[0, 0], [50, 0], [50, 40], [900, 40]], [[0, 0], [3000, 0], [3000, 3000], [1000, 3000], [1000, -2000]]] as Point[][]) {
    const b = band(path, 500);
    assert.ok(b.length >= 4 && b.length <= 64 && isSimple(b), JSON.stringify(path));
  }
});

test("routes among 60 machines: square, clear of every machine, and quick", () => {
  const at = Array.from({ length: 60 }, (_, i): Point => [2000 + (i % 15) * 3800, 3000 + Math.floor(i / 15) * 5000]);
  const { d, ids } = floor(at);
  let x = d;
  const t0 = performance.now();
  for (let i = 0; i + 1 < ids.length; i++) x = addBelt(x, ids[i], ids[i + 1], id);
  for (const [a, b] of [[0, 59], [59, 0], [7, 40], [44, 2]]) x = addBelt(x, ids[a], ids[b], id);
  const each = (performance.now() - t0) / x.links.length;
  clear(x);
  assert.equal(beltItems(x).size, 63);
  assert.ok(each < 25, `${each.toFixed(1)} ms a belt`);
  const t1 = performance.now();
  followBelts(x, shiftItems(x, [ids[20]], 500, 700));
  assert.ok(performance.now() - t1 < 150, "one machine moved");
  const box = (i: number) => ({ x: at[i][0], y: at[i][1], w: 2000, d: 2000 });
  assert.ok(routeBelt(box(0), box(16), { obstacles: at.map((_, i) => box(i)).filter((_, i) => i !== 0 && i !== 16), floor: { w: 60_000, d: 24_000 }, width: 500 }).length >= 3);
});

test("a loose conveyor touching two machines is offered, and nothing changes until it is taken", () => {
  const { d, ids: [a, b] } = floor([[2000, 4000], [8000, 4000]]);
  let x = addShape(d, "c1", "conveyor", [4000, 5000], [8000, 5000], 100);
  x = addShape(x, "c2", "conveyor", [20_000, 2000], [24_000, 2000], 100);   // touches nothing
  const before = JSON.stringify(x);
  assert.deepEqual(attachOffers(x), [{ item: "c1", from: a, to: b, width_mm: 500 }]);
  assert.equal(JSON.stringify(x), before);
  const done = attachBelts(x, attachOffers(x), id);
  assert.equal(beltOf(done, "c1")!.from_item, a);
  assert.deepEqual(attachOffers(done), []);
  const reversed: Drawing = { ...x, links: [{ id: "old", from_item: b, to_item: a, kind: "product", buffer_units: 5, path: [] }] };
  const kept = beltOf(attachBelts(reversed, attachOffers(reversed), id), "c1")!;
  assert.deepEqual([kept.id, kept.from_item, kept.buffer_units], ["old", b, 5], "the link drawn decides the way");
});

/** (from machine, to machine, kind) of the drawing, followed through conveyors, as the server reads it. */
function machineFlow(d: Drawing) {
  const byId = new Map(d.items.map((i) => [i.id, i]));
  const walk = (from: string, seen = new Set<string>()): string[] => d.links.filter((l) => l.from_item === from && !seen.has(l.to_item)).flatMap((l) => {
    seen.add(l.to_item);
    const to = byId.get(l.to_item)!;
    return to.machine_id ? [`${to.machine_id}:${l.kind}`] : walk(to.id, seen);
  });
  return d.items.filter((i) => i.machine_id).map((i) => `${i.machine_id}>${walk(i.id).sort()}`).sort();
}

/** Each stored sample layout, as an old drawing: flow order, areas and what feeds what are the same before and after. */
const samples: [string, Drawing][] = [
  ["the editor's own sample", sampleDrawing([1, 2, 3, 4].map((i) => ({ id: `s${i}`, name: `Sample ${i}` })))],
  ["the sample plant", samplePlant as unknown as Drawing],
  ...[5, 14, 60].map((k): [string, Drawing] => [`the map's ${k} machines`, drawingFrom(sampleLayout(sampleMachines(k)) as Layout)]),
];
for (const [name, old] of samples) {
  test(`migrating ${name} keeps flow order, areas and what feeds what`, () => {
    const offers = attachOffers(old);
    const next = attachBelts(old, offers, id);
    const read = (x: Drawing) => {
      const drawn = x as unknown as Layout, order = flowOrder(drawn);
      return { order, areas: suggestAreas(drawn, order), flow: machineFlow(x), buffers: x.links.map((l) => l.buffer_units).sort(), items: x.items.length };
    };
    assert.deepEqual(read(next), read(old));
    for (const o of offers) assert.ok(beltOf(next, o.item));
    if (name === "the sample plant") assert.equal(offers.length, 4);
    if (offers.length) clear(next);
  });
}
