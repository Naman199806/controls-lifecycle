/**
 * Brief 351: belts that stay attached. A belt is a flow link with a conveyor item that draws it (`link.belt`): the link
 * says what feeds what (every view reads it as before) and the conveyor's footprint is a band along the link's path.
 * Pure. A link without a belt, and a conveyor without a link, still work.
 */
import { bounds, centre } from "./logic";
import type { Box } from "./guides";
import { crosses, routeBelt, tidyPath } from "./route";
import type { Drawing, Item, Link, Point } from "./types";

export const BELT_WIDTH_MM = 500;
export const BELT_HEIGHT_MM = 900;
/** Units on a metre of belt until a person says otherwise: only for the suggested buffer. */
export const PER_METRE = 2;
/** A loose conveyor's end this near a machine touches it. */
const TOUCH_MM = 300;
/** The shortest belt left on each side of a machine that joins a line. */
const STUB_MM = 600;

const clamp = (v: number, lo: number, hi: number) => Math.min(Math.max(v, lo), Math.max(lo, hi));
const same = (a: unknown, b: unknown) => a === b || JSON.stringify(a) === JSON.stringify(b);
const boxOf = (i: Item): Box => bounds(i.footprint as Point[]);
const solid = (i: Item) => i.kind === "machine" || i.kind === "wall";

export const beltItems = (d: Drawing): Set<string> => new Set(d.links.flatMap((l) => (l.belt ? [l.belt.item_id] : [])));
export const beltOf = (d: Drawing, itemId: string): Link | undefined => d.links.find((l) => l.belt?.item_id === itemId);
export const beltLength = (path: readonly Point[]) => path.slice(1).reduce((sum, p, i) => sum + Math.hypot(p[0] - path[i][0], p[1] - path[i][1]), 0);
export const suggestBuffer = (lengthMm: number, perMetre: number) => clamp(Math.round((lengthMm / 1000) * perMetre), 0, 1_000_000);

/* ---------- the band drawn along a route ---------- */

const side = (a: Point, b: Point, c: Point) => Math.sign((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]));
const within = (a: Point, b: Point, p: Point) =>
  Math.min(a[0], b[0]) <= p[0] && p[0] <= Math.max(a[0], b[0]) && Math.min(a[1], b[1]) <= p[1] && p[1] <= Math.max(a[1], b[1]);

/** The server's rule for a footprint (`rules.layout_checks`): no corner twice and no edges crossing. */
export function isSimple(poly: readonly Point[]): boolean {
  if (new Set(poly.map((p) => p.join())).size !== poly.length) return false;
  const n = poly.length;
  for (let i = 0; i < n; i++) {
    for (let j = i + 2; j < n; j++) {
      if (i === 0 && j === n - 1) continue;
      const [a, b, c, d] = [poly[i], poly[(i + 1) % n], poly[j], poly[(j + 1) % n]];
      const d1 = side(c, d, a), d2 = side(c, d, b), d3 = side(a, b, c), d4 = side(a, b, d);
      if (d1 * d2 < 0 && d3 * d4 < 0) return false;
      if ((!d1 && within(c, d, a)) || (!d2 && within(c, d, b)) || (!d3 && within(a, b, c)) || (!d4 && within(a, b, d))) return false;
    }
  }
  return true;
}

/** Out along one side of the path and back along the other, `width` apart, with square (mitred) corners. */
function offset(path: readonly Point[], width: number): Point[] {
  const h = width / 2;
  const normals = path.slice(1).map((p, i): Point => {
    const dx = p[0] - path[i][0], dy = p[1] - path[i][1], len = Math.hypot(dx, dy) || 1;
    return [-dy / len, dx / len];
  });
  const at = (p: Point, i: number, s: number): Point => {
    const a = normals[Math.max(0, i - 1)], b = normals[Math.min(i, normals.length - 1)];
    const k = (s * h) / Math.max(0.3, 1 + a[0] * b[0] + a[1] * b[1]);
    return [Math.round((p[0] + (a[0] + b[0]) * k) * 10) / 10 + 0, Math.round((p[1] + (a[1] + b[1]) * k) * 10) / 10 + 0];
  };
  return [...path.map((p, i) => at(p, i, -1)), ...path.map((p, i) => at(p, i, 1)).reverse()];
}

/** The conveyor's footprint. A route the band cannot follow without crossing itself is drawn along its longest run. */
export function band(path: readonly Point[], width: number): Point[] {
  let line = tidyPath(path);
  if (line.length < 2 || beltLength(line) < 100) {
    const [x, y] = line[0] ?? path[0];
    line = [[x - 50, y], [x + 50, y]];
  }
  const inner = line.slice(1).map((p, i) => Math.hypot(p[0] - line[i][0], p[1] - line[i][1]));
  const out = offset(line, line.length > 2 ? Math.min(width, Math.max(10, Math.min(...inner) * 0.9)) : width);
  if (out.length <= 64 && isSimple(out)) return out;
  const longest = inner.indexOf(Math.max(...inner));
  return offset([line[longest], line[longest + 1]], width);
}

/* ---------- following the machines ---------- */

/** Product already comes back the other way: an earlier link from `to` to `from`. */
const isLoop = (d: Drawing, l: Link) => {
  for (const o of d.links) {
    if (o === l) return false;
    if (o.from_item === l.to_item && o.to_item === l.from_item) return true;
  }
  return false;
};

/** Route one belt on the drawing as it is, and draw its conveyor along the route. */
function draw(d: Drawing, l: Link, items: Map<string, Item>, boxes: ReadonlyArray<{ id: string; box: Box }>): { link: Link; item: Item } | null {
  const a = items.get(l.from_item), b = items.get(l.to_item), item = l.belt && items.get(l.belt.item_id);
  if (!a || !b || !item || !l.belt) return null;
  const path = routeBelt(boxOf(a), boxOf(b), {
    obstacles: boxes.filter((o) => o.id !== a.id && o.id !== b.id).map((o) => o.box),
    floor: { w: d.width_mm, d: d.depth_mm }, width: l.belt.width_mm, corners: l.belt.corners as Point[], loop: isLoop(d, l),
  });
  const footprint = band(path, l.belt.width_mm);
  return {
    link: same(l.path, path) ? l : { ...l, path },
    item: same(item.footprint, footprint) && !item.rotation_deg ? item : { ...item, footprint, rotation_deg: 0 },
  };
}

const solids = (d: Drawing) => d.items.filter(solid).map((i) => ({ id: i.id, box: boxOf(i) }));

/** Route the named belts afresh. */
export function reroute(d: Drawing, linkIds: ReadonlySet<string>): Drawing {
  if (!linkIds.size) return d;
  const items = new Map(d.items.map((i) => [i.id, i])), boxes = solids(d);
  const nextItems = new Map<string, Item>();
  let changed = false;
  const links = d.links.map((l) => {
    const done = linkIds.has(l.id) ? draw(d, l, items, boxes) : null;
    if (!done) return l;
    if (done.item !== items.get(done.item.id)) nextItems.set(done.item.id, done.item);
    changed ||= done.link !== l;
    return done.link;
  });
  if (!changed && !nextItems.size) return d;
  return { ...d, links: changed ? links : d.links, items: nextItems.size ? d.items.map((i) => nextItems.get(i.id) ?? i) : d.items };
}

/** How far a footprint was moved, when it only moved. */
function step(was: Item | undefined, is: Item | undefined): Point | null {
  if (!was || !is || was === is) return null;
  const dx = is.footprint[0][0] - was.footprint[0][0], dy = is.footprint[0][1] - was.footprint[0][1];
  const only = is.footprint.length === was.footprint.length
    && is.footprint.every((p, n) => Math.abs(p[0] - was.footprint[n][0] - dx) < 0.01 && Math.abs(p[1] - was.footprint[n][1] - dy) < 0.01);
  return only ? [dx, dy] : null;
}

/**
 * The drawing after a change, with every belt that the change reaches following: its machines moved, turned or were
 * sized, its own settings changed, or something was put in its way (or taken out of it). Kept corners stay where the
 * person put them, and travel with the belt when both its machines move together.
 */
export function followBelts(before: Drawing, after: Drawing): Drawing {
  if (before === after || !after.links.some((l) => l.belt)) return after;
  const old = new Map(before.items.map((i) => [i.id, i])), items = new Map(after.items.map((i) => [i.id, i]));
  const oldLinks = new Map(before.links.map((l) => [l.id, l]));
  const moved = (id: string) => !same(old.get(id)?.footprint, items.get(id)?.footprint);
  const stirred = [...after.items.filter((i) => solid(i) && moved(i.id)), ...before.items.filter((i) => solid(i) && !items.has(i.id))];
  const todo = new Set<string>();
  let pinned = false;
  const links = after.links.map((l) => {
    if (!l.belt) return l;
    const was = oldLinks.get(l.id);
    let next = l;
    const a = step(old.get(l.from_item), items.get(l.from_item)), b = step(old.get(l.to_item), items.get(l.to_item));
    if (a && b && a[0] === b[0] && a[1] === b[1] && l.belt.corners.length && same(was?.belt?.corners, l.belt.corners)) {
      pinned = true;
      next = { ...l, belt: { ...l.belt, corners: l.belt.corners.map(([x, y]): Point => [clamp(x + a[0], 0, after.width_mm), clamp(y + a[1], 0, after.depth_mm)]) } };
    }
    const own = !was || !same(was.belt, l.belt) || was.from_item !== l.from_item || was.to_item !== l.to_item
      || moved(l.from_item) || moved(l.to_item) || moved(l.belt.item_id) || before.width_mm !== after.width_mm || before.depth_mm !== after.depth_mm;
    const path = l.path as Point[];
    const reached = !own && stirred.length > 0 && (path.length !== 2 || stirred.some((s) =>
      items.has(s.id) && path.slice(1).some((p, n) => crosses(path[n], p, boxOf(s), l.belt!.width_mm / 2))));
    if (own || reached) todo.add(l.id);
    return next;
  });
  return reroute(pinned ? { ...after, links } : after, todo);
}

/* ---------- pulling, reversing, dragging a corner ---------- */

const nextName = (d: Drawing) => {
  const used = d.items.map((i) => /^Conveyor (\d+)$/.exec(i.label)?.[1]).filter(Boolean).map(Number);
  return `Conveyor ${Math.max(0, ...used) + 1}`;
};

const conveyor = (d: Drawing, id: string, width: number, height = BELT_HEIGHT_MM): Item => ({
  id, kind: "conveyor", machine_id: null, label: nextName(d), footprint: band([[0, 0], [1000, 0]], width), height_mm: height, rotation_deg: 0, z: 1,
});

/** A belt from one machine to another, and the flow link with it. A link already there gets the belt. */
export function addBelt(d: Drawing, from: string, to: string, newId: () => string, width = BELT_WIDTH_MM): Drawing {
  if (from === to || !d.items.some((i) => i.id === from) || !d.items.some((i) => i.id === to)) return d;
  const had = d.links.find((l) => l.from_item === from && l.to_item === to);
  if (had?.belt) return d;
  const item = conveyor(d, newId(), width);
  const belt = { item_id: item.id, width_mm: width, corners: [] };
  const link: Link = had ? { ...had, belt } : { id: newId(), from_item: from, to_item: to, kind: "product", buffer_units: null, path: [], belt };
  const links = had ? d.links.map((l) => (l === had ? link : l)) : [...d.links, link];
  return reroute({ ...d, items: [...d.items, item], links }, new Set([link.id]));
}

/** The product runs the other way. */
export function reverseBelt(d: Drawing, linkId: string): Drawing {
  const l = d.links.find((x) => x.id === linkId);
  if (!l || d.links.some((x) => x.from_item === l.to_item && x.to_item === l.from_item)) return d;
  const path = [...l.path].reverse();
  const belt = l.belt && { ...l.belt, corners: [...l.belt.corners].reverse() };
  const items = belt && path.length > 1
    ? d.items.map((i) => (i.id === belt.item_id ? { ...i, footprint: band(path as Point[], belt.width_mm) } : i)) : d.items;
  return { ...d, items, links: d.links.map((x) => (x === l ? { ...l, from_item: l.to_item, to_item: l.from_item, path, belt } : x)) };
}

export function setBelt(d: Drawing, linkId: string, patch: { width_mm?: number; corners?: Point[] }): Drawing {
  const l = d.links.find((x) => x.id === linkId);
  if (!l?.belt) return d;
  return followBelts(d, { ...d, links: d.links.map((x) => (x === l ? { ...l, belt: { ...l.belt!, ...patch } } : x)) });
}

/** How far along the path the nearest point to `p` is, and how far off it. */
export function along(path: readonly Point[], p: Point): { at: number; off: number; segment: number; on: Point } {
  let best = { at: 0, off: Infinity, segment: 0, on: path[0] as Point }, run = 0;
  for (let i = 0; i + 1 < path.length; i++) {
    const [a, b] = [path[i], path[i + 1]], dx = b[0] - a[0], dy = b[1] - a[1], len = Math.hypot(dx, dy);
    const t = len ? clamp(((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (len * len), 0, 1) : 0;
    const on: Point = [a[0] + dx * t, a[1] + dy * t], off = Math.hypot(p[0] - on[0], p[1] - on[1]);
    if (off < best.off) best = { at: run + len * t, off, segment: i, on };
    run += len;
  }
  return best;
}

/** The places a person may take hold of: each corner of the belt, and the middle of its longest run. */
export function cornerHandles(l: Link): Point[] {
  const path = l.path as Point[];
  if (path.length < 2) return [];
  const runs = path.slice(1).map((p, i) => Math.hypot(p[0] - path[i][0], p[1] - path[i][1]));
  const i = runs.indexOf(Math.max(...runs));
  const middle: Point = [(path[i][0] + path[i + 1][0]) / 2, (path[i][1] + path[i + 1][1]) / 2];
  const out = [...path.slice(1, -1), ...((l.belt?.corners ?? []) as Point[])];
  return [...out, middle].filter((p, n, all) => all.findIndex((q) => Math.hypot(p[0] - q[0], p[1] - q[1]) < 1) === n);
}

/** A corner taken at `from` and let go at `to`: from now on the belt goes through there. */
export function dragCorner(d: Drawing, linkId: string, from: Point, to: Point, grid: number): Drawing {
  const l = d.links.find((x) => x.id === linkId);
  if (!l?.belt || l.path.length < 2) return d;
  const half = l.belt.width_mm / 2, fit = (v: number, max: number) => Math.round(clamp(grid > 0 ? Math.round(v / grid) * grid : v, half, max - half));
  const point: Point = [fit(to[0], d.width_mm), fit(to[1], d.depth_mm)];
  const corners = [...(l.belt.corners as Point[])];
  const held = corners.findIndex((c) => Math.hypot(c[0] - from[0], c[1] - from[1]) < 1);
  if (held >= 0) corners[held] = point;
  else {
    const at = along(l.path as Point[], from).at;
    const n = corners.findIndex((c) => along(l.path as Point[], c).at > at);
    corners.splice(n < 0 ? corners.length : n, 0, point);
  }
  return setBelt(d, linkId, { corners: corners.slice(0, 30) });
}

/* ---------- a machine joins a line, or leaves it ---------- */

/** The belt a box stands on, if it is not one of its own. */
export function beltUnder(d: Drawing, box: Box, itemId: string): Link | undefined {
  if (d.links.some((l) => l.from_item === itemId || l.to_item === itemId)) return undefined;
  return d.links.find((l) => !!l.belt && l.path.slice(1).some((p, n) => crosses(l.path[n] as Point, p as Point, box, 0)));
}

const overlaps = (a: Box, b: Box) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.d && b.y < a.y + a.d;
const shifted = (i: Item, dx: number, dy: number): Item => ({ ...i, footprint: i.footprint.map(([x, y]): Point => [x + dx, y + dy]) });

/**
 * A machine with no links, standing on a belt, joins the line there: the belt splits in two, what product goes through it
 * next, and the buffer stays with the part that feeds the machine further on. The machines further on step along only
 * when there is room for all of them on the floor.
 */
export function joinAt(d: Drawing, machineId: string, newId: () => string): Drawing {
  const m = d.items.find((i) => i.id === machineId);
  if (!m || m.kind !== "machine") return d;
  const link = beltUnder(d, boxOf(m), m.id);
  const a = d.items.find((i) => i.id === link?.from_item), b = d.items.find((i) => i.id === link?.to_item);
  if (!link?.belt || !a || !b) return d;
  const path = link.path as Point[], here = along(path, centre(m.footprint as Point[]));
  const [p, q] = [path[here.segment], path[here.segment + 1]];
  const axis = Math.abs(q[0] - p[0]) >= Math.abs(q[1] - p[1]) ? 0 : 1;
  const way = q[axis] >= p[axis] ? 1 : -1;
  const size = (i: Item) => (axis ? boxOf(i).d : boxOf(i).w);

  let items = d.items;
  const centreAlong = [here.on[0], here.on[1]];
  if (path.length === 2) {
    const near = (i: Item, s: number) => centre(i.footprint as Point[])[axis] + (s * way * size(i)) / 2;
    const start = near(a, 1);
    let room = (near(b, -1) - start) * way;
    const need = size(m) + STUB_MM * 2;
    if (need > room) {
      // Everything the product reaches from `b`, standing further on than `a`, steps along together.
      const onward = new Set([b.id]), todo = [b.id];
      while (todo.length) {
        const id = todo.pop()!;
        for (const l of d.links) {
          if (l.from_item !== id || onward.has(l.to_item) || l.to_item === a.id || l.to_item === m.id) continue;
          onward.add(l.to_item);
          todo.push(l.to_item);
        }
      }
      const by = Math.ceil((need - room) / 100) * 100 * way;
      const [dx, dy] = axis ? [0, by] : [by, 0];
      const carried = beltItems(d);
      const moving = d.items.filter((i) => onward.has(i.id) && !carried.has(i.id));
      const after = moving.map((i) => shifted(i, dx, dy));
      const still = d.items.filter((i) => solid(i) && !onward.has(i.id) && i.id !== m.id);
      const fits = after.every((i) => {
        const x = boxOf(i);
        return !i.locked && x.x >= 0 && x.y >= 0 && x.x + x.w <= d.width_mm && x.y + x.d <= d.depth_mm
          && !(solid(i) && still.some((o) => overlaps(x, boxOf(o))));
      });
      if (fits) {
        const by_ = new Map(after.map((i) => [i.id, i]));
        items = items.map((i) => by_.get(i.id) ?? i);
        room += Math.abs(by);
      }
    }
    if (room >= need) {
      const lo = STUB_MM + size(m) / 2;
      centreAlong[axis] = start + way * clamp((centreAlong[axis] - start) * way, lo, room - lo);
    }
  }
  const box = boxOf(m);
  const fit = (v: number, half: number, max: number) => Math.round(clamp(v, half, max - half));
  const to: Point = [fit(centreAlong[0], box.w / 2, d.width_mm), fit(centreAlong[1], box.d / 2, d.depth_mm)];
  const placed = shifted(m, to[0] - box.x - box.w / 2, to[1] - box.y - box.d / 2);
  items = items.map((i) => (i.id === m.id ? placed : i));

  const at = along(path, to).at;
  const corners = link.belt.corners as Point[];
  const item = items.find((i) => i.id === link.belt!.item_id)!;
  const second = conveyor(d, newId(), link.belt.width_mm, item.height_mm);
  const up: Link = { ...link, to_item: m.id, buffer_units: null, path: [], belt: { ...link.belt, corners: corners.filter((c) => along(path, c).at <= at) } };
  const down: Link = { ...link, id: newId(), from_item: m.id, path: [], belt: { ...link.belt, item_id: second.id, corners: corners.filter((c) => along(path, c).at > at) } };
  const links = d.links.flatMap((l) => (l === link ? [up, down] : [l]));
  const joined: Drawing = { ...d, items: [...items, second], links };
  return reroute(followBelts(d, joined), new Set([up.id, down.id]));
}

export interface Join { from: string; to: string }

/** What removing these machines cut: who fed them and whom they fed, when both are still there. */
export function joinOffers(before: Drawing, after: Drawing): Join[] {
  const left = new Set(after.items.map((i) => i.id));
  const out: Join[] = [];
  for (const m of before.items) {
    if (m.kind !== "machine" || left.has(m.id)) continue;
    const ends = (mine: "from_item" | "to_item", other: "from_item" | "to_item") =>
      before.links.filter((l) => l.kind === "product" && l[mine] === m.id && left.has(l[other])).map((l) => l[other]);
    for (const from of ends("to_item", "from_item")) {
      for (const to of ends("from_item", "to_item")) if (from !== to && !after.links.some((l) => l.from_item === from && l.to_item === to)) out.push({ from, to });
    }
  }
  return out.slice(0, 4);
}

/* ---------- old drawings: loose conveyors ---------- */

/** The two ends of a conveyor's centre line, and its width. */
function spine(it: Item): { from: Point; to: Point; width: number } | null {
  const ring = it.footprint as Point[], n = ring.length;
  const mid = (a: Point, b: Point): Point => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
  const dist = (a: Point, b: Point) => Math.hypot(b[0] - a[0], b[1] - a[1]);
  if (n === 4) {
    const [p, q, r, s] = ring;
    return dist(p, q) >= dist(q, r) ? { from: mid(p, s), to: mid(q, r), width: dist(p, s) } : { from: mid(p, q), to: mid(s, r), width: dist(p, q) };
  }
  if (n < 6 || n % 2) return null;
  return { from: mid(ring[0], ring[n - 1]), to: mid(ring[n / 2 - 1], ring[n / 2]), width: dist(ring[0], ring[n - 1]) };
}

export interface Offer { item: string; from: string; to: string; width_mm: number }

/** Loose conveyors that touch a machine at each end. Nothing is changed until a person says so. */
export function attachOffers(d: Drawing): Offer[] {
  const taken = beltItems(d);
  for (const l of d.links) { taken.add(l.from_item); taken.add(l.to_item); }
  const machines = d.items.filter((i) => i.kind === "machine").map((i) => ({ id: i.id, box: boxOf(i) }));
  const nearest = ([x, y]: Point) => {
    let best: string | null = null, off = TOUCH_MM;
    for (const m of machines) {
      const far = Math.hypot(Math.max(m.box.x - x, 0, x - m.box.x - m.box.w), Math.max(m.box.y - y, 0, y - m.box.y - m.box.d));
      if (far <= off) { best = m.id; off = far; }
    }
    return best;
  };
  const out: Offer[] = [], pairs = new Set<string>();
  for (const it of d.items) {
    if (it.kind !== "conveyor" || it.locked || taken.has(it.id)) continue;
    const s = spine(it);
    let from = s && nearest(s.from), to = s && nearest(s.to);
    if (!s || !from || !to || from === to) continue;
    const has = (x: string, y: string) => d.links.find((l) => l.from_item === x && l.to_item === y);
    // A link already drawn decides which way the product runs.
    if (!has(from, to) && has(to, from)) [from, to] = [to, from];
    const pair = [from, to].sort().join();
    if (pairs.has(pair) || has(from, to)?.belt) continue;
    pairs.add(pair);
    out.push({ item: it.id, from, to, width_mm: Math.round(clamp(s.width, 100, 5000)) });
  }
  return out;
}

/** The offered conveyors become belts: the link that was there gets one, or one is made. */
export function attachBelts(d: Drawing, offers: readonly Offer[], newId: () => string): Drawing {
  let links = d.links;
  const done = new Set<string>();
  for (const o of offers) {
    const had = links.find((l) => l.from_item === o.from && l.to_item === o.to);
    if (had?.belt) continue;
    const belt = { item_id: o.item, width_mm: o.width_mm, corners: [] };
    const link: Link = had ? { ...had, belt } : { id: newId(), from_item: o.from, to_item: o.to, kind: "product", buffer_units: null, path: [], belt };
    links = had ? links.map((l) => (l === had ? link : l)) : [...links, link];
    done.add(link.id);
  }
  return done.size ? reroute({ ...d, links }, done) : d;
}
