/**
 * Brief 350: what is done to one or several picked items: move, turn, size, line up, space, copy, paste, lock, remove.
 * Pure. A locked item is left alone by all of it (copying aside), and nothing here takes an item off the floor.
 */
import type { Box } from "./guides";
import { MIN_SIZE_MM, bounds, centre, removeItem, reshape, snap, turn } from "./logic";
import type { Drawing, Item, Link, Point } from "./types";

export type Side = [-1 | 0 | 1, -1 | 0 | 1];
export type Align = "left" | "centre" | "right" | "top" | "middle" | "bottom";

const tidy = (v: number) => Math.round(v * 1000) / 1000 + 0;
const clamp = (v: number, lo: number, hi: number) => Math.min(Math.max(v, lo), Math.max(lo, hi));

export const floorBox = (d: Drawing): Box => ({ x: 0, y: 0, w: d.width_mm, d: d.depth_mm });

/** The picked ids that may be changed: items on the drawing that are not locked. */
export const movable = (d: Drawing, ids: readonly string[]): string[] => {
  const picked = new Set(ids);
  return d.items.filter((i) => picked.has(i.id) && !i.locked).map((i) => i.id);
};

/** As `movable`, without the belts that follow their machines (brief 351) unless both of those are picked too. */
const placeable = (d: Drawing, ids: readonly string[]): string[] => {
  const picked = new Set(ids);
  const held = new Set(d.links.flatMap((l) => (l.belt && !(picked.has(l.from_item) && picked.has(l.to_item)) ? [l.belt.item_id] : [])));
  return movable(d, ids).filter((id) => !held.has(id));
};

const itemsOf = (d: Drawing, ids: readonly string[]) => {
  const picked = new Set(ids);
  return d.items.filter((i) => picked.has(i.id));
};

const boxOfItems = (items: readonly Item[]): Box => bounds(items.flatMap((i) => i.footprint as Point[]));

export function groupBox(d: Drawing, ids: readonly string[]): Box | null {
  const items = itemsOf(d, ids);
  return items.length ? boxOfItems(items) : null;
}

/** Each item by its own step. A belt's drawn path follows its ends, and all of it when both ends took the same step. */
function shiftEach(d: Drawing, steps: ReadonlyMap<string, Point>): Drawing {
  if (![...steps.values()].some(([x, y]) => x || y)) return d;
  const by = (p: Point, [dx, dy]: Point): Point => [tidy(p[0] + dx), tidy(p[1] + dy)];
  const inside = (p: Point): Point => [clamp(p[0], 0, d.width_mm), clamp(p[1], 0, d.depth_mm)];
  const items = d.items.map((i) => {
    const step = steps.get(i.id);
    return step ? { ...i, footprint: i.footprint.map((p) => by(p as Point, step)) } : i;
  });
  const links = d.links.map((l) => {
    const from = steps.get(l.from_item), to = steps.get(l.to_item);
    if (!l.path.length || (!from && !to)) return l;
    const whole = from && to && from[0] === to[0] && from[1] === to[1] ? from : null;
    const path = (l.path as Point[]).map((p, n) => {
      const step = whole ?? (n === 0 ? from : n === l.path.length - 1 ? to : undefined);
      return step ? inside(by(p, step)) : p;
    });
    return { ...l, path };
  });
  return { ...d, items, links };
}

export const shiftItems = (d: Drawing, ids: readonly string[], dx: number, dy: number): Drawing =>
  shiftEach(d, new Map(ids.map((id) => [id, [dx, dy] as Point])));

/** Move together by (dx, dy): the group's corner lands on the grid along the way it moved, and it stays on the floor. */
export function moveItems(d: Drawing, ids: readonly string[], dx: number, dy: number, grid: number): Drawing {
  const who = placeable(d, ids), b = groupBox(d, who);
  if (!b) return d;
  const x = clamp(dx ? snap(b.x + dx, grid) : b.x, 0, d.width_mm - b.w);
  const y = clamp(dy ? snap(b.y + dy, grid) : b.y, 0, d.depth_mm - b.d);
  return shiftItems(d, who, tidy(x - b.x), tidy(y - b.y));
}

/** How far a box must move to be back on the floor. */
const back = (b: Box, d: Drawing): Point => [
  tidy(clamp(b.x, 0, d.width_mm - b.w) - b.x), tidy(clamp(b.y, 0, d.depth_mm - b.d) - b.y),
];
const fits = (b: Box, d: Drawing) => b.w <= d.width_mm + 0.01 && b.d <= d.depth_mm + 0.01;
const within = (b: Box, d: Drawing) => b.x >= -0.01 && b.y >= -0.01 && b.x + b.w <= d.width_mm + 0.01 && b.y + b.d <= d.depth_mm + 0.01;

/** Turn one about its own middle, several about the middle of them all. No turn when they could not stay on the floor. */
export function turnItems(d: Drawing, ids: readonly string[], deg: number): Drawing {
  const who = placeable(d, ids), chosen = itemsOf(d, who);
  if (!chosen.length || deg % 360 === 0) return d;
  const before = boxOfItems(chosen);
  const about: Point = [before.x + before.w / 2, before.y + before.d / 2];
  const turned = chosen.map((i) => {
    const pivot = chosen.length === 1 ? centre(i.footprint as Point[]) : about;
    return {
      ...i, footprint: i.footprint.map((p) => turn(p as Point, pivot, deg)),
      rotation_deg: tidy((((i.rotation_deg + deg) % 360) + 360) % 360),
    };
  });
  const after = boxOfItems(turned);
  if (fits(before, d) && !fits(after, d)) return d;
  const [bx, by] = back(after, d);
  const next = new Map(turned.map((i) => [i.id, { ...i, footprint: i.footprint.map((p) => [tidy(p[0] + bx), tidy(p[1] + by)] as Point) }]));
  const step = (id: string): Point => {
    const a = centre(d.items.find((i) => i.id === id)!.footprint as Point[]), b = centre(next.get(id)!.footprint as Point[]);
    return [b[0] - a[0], b[1] - a[1]];
  };
  const links = d.links.map((l) => {
    const from = next.has(l.from_item), to = next.has(l.to_item);
    if (!l.path.length || (!from && !to)) return l;
    const path = (l.path as Point[]).map((p, n): Point => {
      if (from && to && chosen.length > 1) { const q = turn(p, about, deg); return [tidy(q[0] + bx), tidy(q[1] + by)]; }
      const end = n === 0 && from ? l.from_item : n === l.path.length - 1 && to ? l.to_item : null;
      if (!end) return p;
      const s = step(end);
      return [tidy(clamp(p[0] + s[0], 0, d.width_mm)), tidy(clamp(p[1] + s[1], 0, d.depth_mm))];
    });
    return { ...l, path };
  });
  return { ...d, items: d.items.map((i) => next.get(i.id) ?? i), links };
}

export const removeItems = (d: Drawing, ids: readonly string[]): Drawing => movable(d, ids).reduce(removeItem, d);

export function setLocked(d: Drawing, ids: readonly string[], locked: boolean): Drawing {
  const picked = new Set(ids);
  if (!d.items.some((i) => picked.has(i.id) && !!i.locked !== locked)) return d;
  return { ...d, items: d.items.map((i) => (picked.has(i.id) ? { ...i, locked } : i)) };
}

export function alignItems(d: Drawing, ids: readonly string[], how: Align): Drawing {
  const chosen = itemsOf(d, placeable(d, ids));
  if (chosen.length < 2) return d;
  const g = boxOfItems(chosen);
  return shiftEach(d, new Map(chosen.map((i): [string, Point] => {
    const b = bounds(i.footprint as Point[]);
    const dx = how === "left" ? g.x - b.x : how === "right" ? g.x + g.w - b.x - b.w : how === "centre" ? g.x + g.w / 2 - b.x - b.w / 2 : 0;
    const dy = how === "top" ? g.y - b.y : how === "bottom" ? g.y + g.d - b.y - b.d : how === "middle" ? g.y + g.d / 2 - b.y - b.d / 2 : 0;
    return [i.id, [tidy(dx), tidy(dy)]];
  })));
}

/** Equal gaps along whichever way they are spread more; the first and the last hold still. */
export function spaceEvenly(d: Drawing, ids: readonly string[]): Drawing {
  const boxes = itemsOf(d, placeable(d, ids)).map((i) => ({ id: i.id, ...bounds(i.footprint as Point[]) }));
  if (boxes.length < 3) return d;
  const mids = (axis: "x" | "y") => boxes.map((b) => (axis === "x" ? b.x + b.w / 2 : b.y + b.d / 2));
  const spread = (v: number[]) => Math.max(...v) - Math.min(...v);
  const axis = spread(mids("x")) >= spread(mids("y")) ? "x" : "y";
  const size = axis === "x" ? "w" : "d";
  boxes.sort((a, b) => a[axis] + a[size] / 2 - (b[axis] + b[size] / 2));
  const first = boxes[0], last = boxes[boxes.length - 1];
  const gap = (last[axis] + last[size] - first[axis] - boxes.reduce((sum, b) => sum + b[size], 0)) / (boxes.length - 1);
  let at = first[axis] + first[size] + gap;
  const steps = new Map<string, Point>();
  for (const b of boxes.slice(1, -1)) {
    const move = tidy(at - b[axis]);
    steps.set(b.id, axis === "x" ? [move, 0] : [0, move]);
    at += b[size] + gap;
  }
  return shiftEach(d, steps);
}

/** What was copied: the items (never a machine, which is on the floor once) and the links between them. */
export interface Clip { items: Item[]; links: Link[]; machines: string[] }

export function copyItems(d: Drawing, ids: readonly string[]): Clip {
  const chosen = itemsOf(d, ids), items = chosen.filter((i) => i.kind !== "machine");
  const own = new Set(items.map((i) => i.id));
  return {
    items, links: d.links.filter((l) => own.has(l.from_item) && own.has(l.to_item)),
    machines: chosen.filter((i) => i.kind === "machine").map((i) => i.label || "a machine"),
  };
}

const PASTE_STEP_MM = 500;
const NUMBERED = /^(.*?)\s*(\d+)$/;

/** The copies, `step` times 500 mm down and to the right of where they were copied from, still on the floor. */
export function pasteClip(d: Drawing, clip: Clip, step: number, newId: () => string): { drawing: Drawing; ids: string[] } {
  if (!clip.items.length) return { drawing: d, ids: [] };
  const b = boxOfItems(clip.items);
  const dx = clamp(b.x + PASTE_STEP_MM * step, 0, d.width_mm - b.w) - b.x;
  const dy = clamp(b.y + PASTE_STEP_MM * step, 0, d.depth_mm - b.d) - b.y;
  const names = d.items.map((i) => i.label);
  const nextName = (label: string) => {
    const base = NUMBERED.exec(label)?.[1];
    if (base === undefined) return label;
    const used = names.map((n) => NUMBERED.exec(n)).filter((m) => m?.[1] === base).map((m) => Number(m![2]));
    const name = `${base} ${Math.max(0, ...used) + 1}`;
    names.push(name);
    return name;
  };
  const renamed = new Map<string, string>();
  const items = clip.items.map((i) => {
    const id = newId();
    renamed.set(i.id, id);
    return { ...i, id, label: nextName(i.label), locked: false, footprint: i.footprint.map((p) => [tidy(p[0] + dx), tidy(p[1] + dy)] as Point) };
  });
  const links = clip.links.map((l) => ({
    // A copied belt draws the copy of its conveyor, or none.
    ...l, ...(l.belt && { belt: renamed.has(l.belt.item_id) ? { ...l.belt, item_id: renamed.get(l.belt.item_id)! } : null }), id: newId(), from_item: renamed.get(l.from_item)!, to_item: renamed.get(l.to_item)!,
    path: (l.path as Point[]).map((p): Point => [tidy(clamp(p[0] + dx, 0, d.width_mm)), tidy(clamp(p[1] + dy, 0, d.depth_mm))]),
  }));
  return { drawing: { ...d, items: [...d.items, ...items], links: [...d.links, ...links] }, ids: items.map((i) => i.id) };
}

/** Everything that may be picked at once. A locked item is picked only by pressing it, so it is never dragged along. */
export const pickAll = (d: Drawing): string[] => d.items.filter((i) => !i.locked).map((i) => i.id);

/** What a dragged box picks: what it touches. A zone covers much of the floor, so the box must hold all of it. */
export function pickBox(d: Drawing, a: Point, b: Point): string[] {
  const x0 = Math.min(a[0], b[0]), x1 = Math.max(a[0], b[0]), y0 = Math.min(a[1], b[1]), y1 = Math.max(a[1], b[1]);
  return d.items.filter((i) => {
    if (i.locked) return false;
    const r = bounds(i.footprint as Point[]);
    if (i.kind === "zone") return r.x >= x0 && r.y >= y0 && r.x + r.w <= x1 && r.y + r.d <= y1;
    return r.x < x1 && r.x + r.w > x0 && r.y < y1 && r.y + r.d > y0;
  }).map((i) => i.id);
}

/* ---------- sizing from any side or corner, in the item's own (turned) frame ---------- */

const SIDES: Side[] = [[-1, -1], [0, -1], [1, -1], [1, 0], [1, 1], [0, 1], [-1, 1], [-1, 0]];

const ownFrame = (it: Item) => {
  const about = it.footprint[0] as Point;
  const points = (it.footprint as Point[]).map((p) => turn(p, about, -it.rotation_deg));
  return { about, points, box: bounds(points) };
};

/** The eight places to size from, `out` millimetres off the item's sides. */
export function handlePoints(it: Item, out: number): { side: Side; at: Point }[] {
  const { about, box } = ownFrame(it);
  return SIDES.map((side) => ({
    side, at: turn([box.x + (box.w * (side[0] + 1)) / 2 + side[0] * out, box.y + (box.d * (side[1] + 1)) / 2 + side[1] * out], about, it.rotation_deg),
  }));
}

/** The side or corner `side` dragged to `p`: the opposite one holds still. The size snaps to the grid. */
export function resizeSide(d: Drawing, id: string, side: Side, p: Point, grid: number): Drawing {
  const it = d.items.find((i) => i.id === id);
  if (!it || it.locked) return d;
  const { about, points, box } = ownFrame(it), q = turn(p, about, -it.rotation_deg);
  const size = (s: number, to: number, from: number, was: number) =>
    s ? Math.max(MIN_SIZE_MM, snap(s > 0 ? to - from : from + was - to, grid)) : was;
  const w = size(side[0], q[0], box.x, box.w), depth = size(side[1], q[1], box.y, box.d);
  if (w === box.w && depth === box.d) return d;
  const shape = (nw: number, nd: number): Point[] => {
    const x = side[0] < 0 ? box.x + box.w - nw : box.x, y = side[1] < 0 ? box.y + box.d - nd : box.y;
    return points.map((at) => turn([x + (at[0] - box.x) * (nw / (box.w || 1)), y + (at[1] - box.y) * (nd / (box.d || 1))], about, it.rotation_deg));
  };
  let next = shape(w, depth);
  // Past the floor's edge: the largest size on the way there that still fits.
  if (!within(bounds(next), d) && within(bounds(it.footprint as Point[]), d)) {
    let lo = 0, hi = 1;
    for (let n = 0; n < 30; n++) {
      const t = (lo + hi) / 2;
      if (within(bounds(shape(box.w + (w - box.w) * t, box.d + (depth - box.d) * t)), d)) lo = t;
      else hi = t;
    }
    if (lo < 1e-6) return d;
    next = shape(box.w + (w - box.w) * lo, box.d + (depth - box.d) * lo);
  }
  return reshape(d, id, next);
}

/** Handles and belt dots sit around an item and would cover its neighbours once it is small on screen; below this the
 *  bar does the same jobs (brief 353). `px` is millimetres in one screen pixel. */
export const HANDLE_MIN_PX = 48;
export function roomForHandles(footprint: readonly (readonly number[])[], px: number): boolean {
  const xs = footprint.map((p) => p[0]), ys = footprint.map((p) => p[1]);
  return Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys)) / px >= HANDLE_MIN_PX;
}
