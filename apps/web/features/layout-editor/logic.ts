/**
 * Brief 311: the editor's rules, pure and unit-tested. Everything is in millimetres. Footprint points are as drawn (307):
 * `rotation_deg` is already applied to them, so turning an item turns its points, and sizing it works in its own frame
 * (turned back by that angle). Every change returns a new drawing, or the same one when nothing changed.
 */
import type { Drawing, Item, Kind, Layout, Link, Point, Version } from "./types";

export const GRIDS = [0, 50, 100, 250, 500, 1000];
export const MIN_SIZE_MM = 100;
export const CONVEYOR_WIDTH_MM = 500;
export const WALL_WIDTH_MM = 200;
const HISTORY_LIMIT = 200;

export const snap = (v: number, grid: number): number => (grid > 0 ? Math.round(Math.round(v / grid) * grid * 1000) / 1000 : Math.round(v));
const clamp = (v: number, lo: number, hi: number) => Math.min(Math.max(v, lo), Math.max(lo, hi));
const tidy = (v: number) => Math.round(v * 1000) / 1000 + 0;   // + 0 turns -0 into 0

export function bounds(points: readonly Point[]): { x: number; y: number; w: number; d: number } {
  const xs = points.map((p) => p[0]), ys = points.map((p) => p[1]);
  const x = Math.min(...xs), y = Math.min(...ys);
  return { x, y, w: tidy(Math.max(...xs) - x), d: tidy(Math.max(...ys) - y) };
}

export function centre(points: readonly Point[]): Point {
  const b = bounds(points);
  return [b.x + b.w / 2, b.y + b.d / 2];
}

export function turn(p: Point, about: Point, deg: number): Point {
  const a = (deg * Math.PI) / 180, cos = Math.cos(a), sin = Math.sin(a);
  const dx = p[0] - about[0], dy = p[1] - about[1];
  return [tidy(about[0] + dx * cos - dy * sin), tidy(about[1] + dx * sin + dy * cos)];
}

/** The footprint in the item's own frame: turned back by its angle, about its first corner. */
const local = (it: Item): Point[] => it.footprint.map((p) => turn(p as Point, it.footprint[0] as Point, -it.rotation_deg));

export function itemSize(it: Item): { w: number; d: number } {
  const { w, d } = bounds(local(it));
  return { w: Math.round(w), d: Math.round(d) };
}

export function emptyDrawing(width_mm = 30_000, depth_mm = 12_000): Drawing {
  return { units: "mm", width_mm, depth_mm, origin_x_mm: 0, origin_y_mm: 0, rotation_deg: 0, background: null, note: "", items: [], links: [] };
}

/** What gets saved back: the version's own fields, without the read-only ones. */
export function drawingFrom(v: Layout): Drawing {
  return {
    units: v.units, width_mm: v.width_mm, depth_mm: v.depth_mm, origin_x_mm: v.origin_x_mm, origin_y_mm: v.origin_y_mm,
    rotation_deg: v.rotation_deg, note: v.note, background: v.background ?? null,
    // eslint-disable-next-line @typescript-eslint/no-unused-vars
    items: v.items.map(({ machine_name: _name, ...i }) => ({ ...i, kind: i.kind as Kind, machine_id: i.machine_id ?? null }) as Item),
    links: v.links.map((l) => ({ ...l, kind: l.kind as Link["kind"], buffer_units: l.buffer_units ?? null })),
  };
}

/** The version to open: a draft newer than the published layout (the autosaved work), else the published one. */
export function openVersion(versions: readonly Version[]): number | null {
  const newest = versions[0];
  if (!newest) return null;
  const current = versions.find((v) => v.current);
  if (!current || (newest.status === "draft" && newest.version > current.version)) return newest.version;
  return current.version;
}

export function updateItem(d: Drawing, id: string, patch: Partial<Item>): Drawing {
  if (!d.items.some((i) => i.id === id)) return d;
  return { ...d, items: d.items.map((i) => (i.id === id ? { ...i, ...patch } : i)) };
}

/** Replace an item's footprint; the end of each link path at this item moves with its centre. */
export function reshape(d: Drawing, id: string, footprint: Point[], patch: Partial<Item> = {}): Drawing {
  const it = d.items.find((i) => i.id === id);
  if (!it || (JSON.stringify(it.footprint) === JSON.stringify(footprint) && !Object.keys(patch).length)) return d;
  const before = centre(it.footprint as Point[]), after = centre(footprint);
  const shift = (p: Point): Point => [
    tidy(clamp(p[0] + after[0] - before[0], 0, d.width_mm)), tidy(clamp(p[1] + after[1] - before[1], 0, d.depth_mm)),
  ];
  const links = d.links.map((l) => {
    if (!l.path.length || (l.from_item !== id && l.to_item !== id)) return l;
    const path = l.path.map((p, n) =>
      (n === 0 && l.from_item === id) || (n === l.path.length - 1 && l.to_item === id) ? shift(p as Point) : p);
    return { ...l, path };
  });
  return { ...updateItem(d, id, { ...patch, footprint }), links };
}

/** Put the footprint's top-left corner at (x, y), kept inside the drawing. */
export function placeRect(d: Drawing, id: string, x: number, y: number): Drawing {
  const it = d.items.find((i) => i.id === id);
  if (!it || it.locked) return d;
  const b = bounds(it.footprint as Point[]);
  const dx = clamp(x, 0, d.width_mm - b.w) - b.x, dy = clamp(y, 0, d.depth_mm - b.d) - b.y;
  return reshape(d, id, it.footprint.map((p) => [tidy(p[0] + dx), tidy(p[1] + dy)] as Point));
}

/** Drag by (dx, dy): the corner lands on the grid. */
export function moveItem(d: Drawing, id: string, dx: number, dy: number, grid: number): Drawing {
  const it = d.items.find((i) => i.id === id);
  if (!it) return d;
  const b = bounds(it.footprint as Point[]);
  return placeRect(d, id, snap(b.x + dx, grid), snap(b.y + dy, grid));
}

export function rotateItem(d: Drawing, id: string, delta: number): Drawing {
  const it = d.items.find((i) => i.id === id);
  if (!it || it.locked || delta % 360 === 0) return d;
  const about = centre(it.footprint as Point[]);
  return reshape(d, id, it.footprint.map((p) => turn(p as Point, about, delta)),
    { rotation_deg: tidy((((it.rotation_deg + delta) % 360) + 360) % 360) });
}

/** The item's own frame: where its sides start and end on the floor, and how big it is along them. */
export function frame(it: Item): { origin: Point; far: Point; top: Point; w: number; d: number } {
  const b = bounds(local(it));
  const about = it.footprint[0] as Point;
  const at = (p: Point) => turn(p, about, it.rotation_deg);
  return { origin: at([b.x, b.y]), far: at([b.x + b.w, b.y + b.d]), top: at([b.x + b.w / 2, b.y]), w: b.w, d: b.d };
}

/** Size along the item's own sides, holding the corner where they start. */
export function resizeItem(d: Drawing, id: string, w: number, depth: number): Drawing {
  const it = d.items.find((i) => i.id === id);
  if (!it || it.locked) return d;
  const points = local(it), b = bounds(points), { origin } = frame(it);
  const sx = Math.max(MIN_SIZE_MM, w) / (b.w || 1), sy = Math.max(MIN_SIZE_MM, depth) / (b.d || 1);
  // Scale in the item's own frame, then turn about that frame's corner and put the corner back where it was.
  return reshape(d, id, points.map((p) => {
    return turn([origin[0] + (p[0] - b.x) * sx, origin[1] + (p[1] - b.y) * sy], origin, it.rotation_deg);
  }));
}

/** A handle dragged to `p`: the size from the frame's corner to there, on the grid. */
export function resizeTo(d: Drawing, id: string, p: Point, grid: number): Drawing {
  const it = d.items.find((i) => i.id === id);
  if (!it) return d;
  const { origin } = frame(it), q = turn(p, origin, -it.rotation_deg);
  return resizeItem(d, id, snap(q[0] - origin[0], grid), snap(q[1] - origin[1], grid));
}

/** A rotate handle dragged from `from` to `to` around the centre; whole degrees, 15 degree steps when snapping. */
export function rotateTo(d: Drawing, id: string, from: Point, to: Point, grid: number): Drawing {
  const it = d.items.find((i) => i.id === id);
  if (!it) return d;
  const c = centre(it.footprint as Point[]);
  const angle = (p: Point) => (Math.atan2(p[1] - c[1], p[0] - c[0]) * 180) / Math.PI;
  return rotateItem(d, id, snap(angle(to) - angle(from), grid > 0 ? 15 : 0));
}

const rect = (x: number, y: number, w: number, d: number): Point[] => [[x, y], [x + w, y], [x + w, y + d], [x, y + d]];

/** A belt from `a` to `b`, `width` wide: a rectangle turned to the line's angle. */
export function conveyorFootprint(a: Point, b: Point, width: number): { footprint: Point[]; rotation_deg: number } {
  const length = Math.hypot(b[0] - a[0], b[1] - a[1]);
  const deg = tidy(((Math.atan2(b[1] - a[1], b[0] - a[0]) * 180) / Math.PI + 360) % 360);
  return { footprint: rect(a[0], a[1] - width / 2, length, width).map((p) => turn(p, a, deg)), rotation_deg: deg };
}

export type ShapeKind = Exclude<Kind, "machine">;
const SHAPE: Record<ShapeKind, { name: string; z: number; height: number }> = {
  zone: { name: "Zone", z: -10, height: 0 }, conveyor: { name: "Conveyor", z: 1, height: 900 },
  wall: { name: "Wall", z: 0, height: 3000 }, label: { name: "Label", z: 5, height: 0 },
};

/** A shape drawn by dragging from `from` to `to`. A drag shorter than the minimum size draws nothing. */
export function addShape(d: Drawing, id: string, kind: ShapeKind, from: Point, to: Point, grid: number): Drawing {
  const at = (p: Point): Point => [clamp(snap(p[0], grid), 0, d.width_mm), clamp(snap(p[1], grid), 0, d.depth_mm)];
  const a = at(from), b = at(to);
  const { name, z, height } = SHAPE[kind];
  let shape: { footprint: Point[]; rotation_deg: number };
  if (kind === "conveyor" || kind === "wall") {
    // Both are drawn as a line with a thickness; a wall along the floor's edge is kept inside it.
    if (Math.hypot(b[0] - a[0], b[1] - a[1]) < MIN_SIZE_MM * 2) return d;
    const half = kind === "wall" ? WALL_WIDTH_MM / 2 : 0;
    const in_ = (p: Point): Point => [clamp(p[0], half, d.width_mm - half), clamp(p[1], half, d.depth_mm - half)];
    shape = conveyorFootprint(in_(a), in_(b), kind === "wall" ? WALL_WIDTH_MM : CONVEYOR_WIDTH_MM);
  } else {
    const w = Math.abs(b[0] - a[0]), depth = Math.abs(b[1] - a[1]);
    if (w < MIN_SIZE_MM || depth < MIN_SIZE_MM) return d;
    shape = { footprint: rect(Math.min(a[0], b[0]), Math.min(a[1], b[1]), w, depth), rotation_deg: 0 };
  }
  const n = d.items.filter((i) => i.kind === kind).length + 1;
  return { ...d, items: [...d.items, { id, kind, machine_id: null, label: `${name} ${n}`, ...shape, height_mm: height, z }] };
}

export interface MachineRef { id: string; name: string }

export function placeMachine(d: Drawing, id: string, machine: MachineRef, at: Point): Drawing {
  if (d.items.some((i) => i.machine_id === machine.id)) return d;
  const x = clamp(at[0], 0, d.width_mm - 2000), y = clamp(at[1], 0, d.depth_mm - 2000);
  const item: Item = { id, kind: "machine", machine_id: machine.id, label: machine.name, footprint: rect(x, y, 2000, 2000), height_mm: 2000, rotation_deg: 0, z: 2 };
  return { ...d, items: [...d.items, item] };
}

/** Say which machine a box is (the import's usual mistake). A machine is drawn once, so it leaves any other box. */
export function setMachine(d: Drawing, id: string, machine: MachineRef | null): Drawing {
  const it = d.items.find((i) => i.id === id);
  if (!it || it.machine_id === (machine?.id ?? null)) return d;
  const plain = { kind: "zone" as const, machine_id: null };
  const items = d.items.map((i) => {
    if (i.id === id) return machine ? { ...i, kind: "machine" as const, machine_id: machine.id, label: machine.name } : { ...i, ...plain };
    return machine && i.machine_id === machine.id ? { ...i, ...plain } : i;
  });
  return { ...d, items };
}

/** An item goes with its links; a belt's conveyor and link go together (brief 351). */
export function removeItem(d: Drawing, id: string): Drawing {
  if (!d.items.some((i) => i.id === id && !i.locked)) return d;
  const cut = d.links.filter((l) => l.from_item === id || l.to_item === id || l.belt?.item_id === id);
  const gone = new Set([id, ...cut.flatMap((l) => (l.belt ? [l.belt.item_id] : []))]);
  return { ...d, items: d.items.filter((i) => !gone.has(i.id)), links: d.links.filter((l) => !cut.includes(l)) };
}

export function addLink(d: Drawing, id: string, from: string, to: string): Drawing {
  if (from === to || d.links.some((l) => l.from_item === from && l.to_item === to)) return d;
  return { ...d, links: [...d.links, { id, from_item: from, to_item: to, kind: "product", buffer_units: null, path: [] }] };
}

export function updateLink(d: Drawing, id: string, patch: Partial<Link>): Drawing {
  return { ...d, links: d.links.map((l) => (l.id === id ? { ...l, ...patch } : l)) };
}

export function removeLink(d: Drawing, id: string): Drawing {
  const belt = d.links.find((l) => l.id === id)?.belt?.item_id;
  return { ...d, items: belt ? d.items.filter((i) => i.id !== belt) : d.items, links: d.links.filter((l) => l.id !== id) };
}

/** Where to draw a link: its own path, else a line between the two boxes' edges, so the arrow is not under a footprint. */
export function linkPoints(l: Link, from: Item, to: Item): Point[] {
  if (l.path.length > 1) return l.path as Point[];
  const a = centre(from.footprint), b = centre(to.footprint);
  const edge = (it: Item, c: Point, other: Point): Point => {
    const box = bounds(it.footprint), dx = other[0] - c[0], dy = other[1] - c[1];
    const k = Math.min(1, box.w / 2 / Math.abs(dx || 1e-9), box.d / 2 / Math.abs(dy || 1e-9));
    return [tidy(c[0] + dx * k), tidy(c[1] + dy * k)];
  };
  return [edge(from, a, b), edge(to, b, a)];
}

export interface History { past: Drawing[]; present: Drawing; future: Drawing[] }
export const history = (present: Drawing): History => ({ past: [], present, future: [] });
export const canUndo = (h: History) => h.past.length > 0;
export const canRedo = (h: History) => h.future.length > 0;

export function commit(h: History, next: Drawing): History {
  if (next === h.present) return h;
  return { past: [...h.past, h.present].slice(-HISTORY_LIMIT), present: next, future: [] };
}

export function undo(h: History): History {
  if (!canUndo(h)) return h;
  return { past: h.past.slice(0, -1), present: h.past[h.past.length - 1], future: [h.present, ...h.future] };
}

export function redo(h: History): History {
  if (!canRedo(h)) return h;
  return { past: [...h.past, h.present], present: h.future[0], future: h.future.slice(1) };
}

/** What a person is told when their save clashed (brief 324): who saved the newer draft, and when. */
export function clashText(theirs: Pick<Version, "version" | "created_at" | "created_by_name">, when = (iso: string) => new Date(iso).toLocaleString()): string {
  const who = theirs.created_by_name ?? "Someone else (or you in another tab)";
  return `${who} saved version ${theirs.version} of this layout on ${when(theirs.created_at)}, after you opened it. Your latest changes are not saved.`;
}

/* ---------- Brief 349: checks while drawing ----------
 * The two that stop publishing (overlap, outside the floor) mirror `rules.layout_checks` (brief 307), which still decides
 * when the draft is saved and published. The rest is advice about the flow. */

const cross = (o: Point, a: Point, b: Point) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
const signedArea = (poly: readonly Point[]) =>
  poly.reduce((sum, p, i) => { const q = poly[(i + poly.length - 1) % poly.length]; return sum + q[0] * p[1] - p[0] * q[1]; }, 0) / 2;
const inTriangle = (p: Point, a: Point, b: Point, c: Point) => cross(a, b, p) >= 0 && cross(b, c, p) >= 0 && cross(c, a, p) >= 0;

/** Ear clipping for a simple polygon; triangles are counter-clockwise. */
function triangulate(poly: readonly Point[]): Point[][] {
  const pts = signedArea(poly) > 0 ? [...poly] : [...poly].reverse();
  const out: Point[][] = [];
  let cut = true;
  while (pts.length > 3 && cut) {
    cut = false;
    for (let i = 0; i < pts.length && !cut; i++) {
      const a = pts[(i + pts.length - 1) % pts.length], b = pts[i], c = pts[(i + 1) % pts.length];
      const bend = cross(a, b, c);
      if (bend < 0 || (bend > 0 && pts.some((p) => p !== a && p !== b && p !== c && inTriangle(p, a, b, c)))) continue;
      if (bend > 0) out.push([a, b, c]);
      pts.splice(i, 1);
      cut = true;
    }
  }
  if (pts.length === 3 && cross(pts[0], pts[1], pts[2]) > 0) out.push(pts);
  return out;
}

/** Sutherland-Hodgman: `subject` cut to the convex, counter-clockwise `clip`. */
function clipTo(subject: Point[], clip: Point[]): Point[] {
  let out = subject;
  for (let k = 0; k < clip.length && out.length; k++) {
    const a = clip[(k + clip.length - 1) % clip.length], b = clip[k], input = out;
    out = [];
    input.forEach((q, i) => {
      const p = input[(i + input.length - 1) % input.length], sp = cross(a, b, p), sq = cross(a, b, q);
      if (sp >= 0 !== sq >= 0) { const t = sp / (sp - sq); out.push([p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])]); }
      if (sq >= 0) out.push(q);
    });
  }
  return out;
}

const apart = (a: readonly Point[], b: readonly Point[]) => {
  const p = bounds(a), q = bounds(b);
  return p.x + p.w <= q.x || q.x + q.w <= p.x || p.y + p.d <= q.y || q.y + q.d <= p.y;
};

/** Area shared by two simple polygons, mm2. */
export function overlapArea(a: readonly Point[], b: readonly Point[]): number {
  if (apart(a, b)) return 0;
  let total = 0;
  const others = triangulate(b);
  for (const ta of triangulate(a)) {
    for (const tb of others) {
      const cut = clipTo(ta, tb);
      if (cut.length >= 3) total += Math.abs(signedArea(cut));
    }
  }
  return total;
}

const MAX_OVERLAP = 0.05;

export type CheckCode = "overlap" | "out_of_bounds" | "not_connected" | "two_parts" | "not_placed" | "clearance";
/** One line of the checks list. Pressing it picks `item_ids[0]`, or `machine_id` in the list of machines to place. */
export interface Check { code: CheckCode; message: string; blocks: boolean; item_ids: string[]; machine_id?: string }

const checkName = (i: Item) => i.label || `${i.kind} ${i.id.slice(0, 4)}`;

function blockingChecks(d: Drawing): Check[] {
  const out: Check[] = [];
  const outside = (pts: readonly Point[]) => pts.some(([x, y]) => x < -1e-9 || y < -1e-9 || x > d.width_mm + 1e-9 || y > d.depth_mm + 1e-9);
  for (const it of d.items) {
    if (outside(it.footprint)) out.push({ code: "out_of_bounds", message: `${checkName(it)} reaches outside the floor`, blocks: true, item_ids: [it.id] });
  }
  for (const l of d.links) {
    if (outside(l.path as Point[])) out.push({ code: "out_of_bounds", message: "A belt reaches outside the floor", blocks: true, item_ids: [l.from_item] });
  }
  const boxes = d.items.filter((i) => i.kind === "machine").map((i) => ({ i, area: Math.abs(signedArea(i.footprint)) })).filter((m) => m.area > 0);
  boxes.forEach((a, n) => {
    for (const b of boxes.slice(n + 1)) {
      if (overlapArea(a.i.footprint, b.i.footprint) / Math.min(a.area, b.area) <= MAX_OVERLAP + 1e-9) continue;
      out.push({ code: "overlap", message: `${checkName(a.i)} and ${checkName(b.i)} overlap`, blocks: true, item_ids: [a.i.id, b.i.id] });
    }
  });
  return out;
}

/** Product and scrap links are the flow; a machine joined only by a utility link is a service machine, not a break. */
function flowChecks(d: Drawing): Check[] {
  const boxes = d.items.filter((i) => i.kind === "machine");
  if (boxes.length < 2) return [];
  const linked = new Set(d.links.flatMap((l) => [l.from_item, l.to_item]));
  const out: Check[] = boxes.filter((m) => !linked.has(m.id))
    .map((m) => ({ code: "not_connected", message: `${checkName(m)} is not connected`, blocks: false, item_ids: [m.id] }));

  const next = new Map<string, string[]>(), near = new Map<string, string[]>();
  const add = (map: Map<string, string[]>, a: string, b: string) => map.set(a, [...(map.get(a) ?? []), b]);
  for (const l of d.links) {
    if (l.kind === "utility") continue;
    add(next, l.from_item, l.to_item);
    add(near, l.from_item, l.to_item);
    add(near, l.to_item, l.from_item);
  }
  const reach = (from: string, map: Map<string, string[]>) => {
    const seen = new Set([from]), todo = [from];
    while (todo.length) for (const id of map.get(todo.pop()!) ?? []) if (!seen.has(id)) { seen.add(id); todo.push(id); }
    return seen;
  };
  const left = (m: Item) => bounds(m.footprint).x;
  const done = new Set<string>(), parts: Item[][] = [];
  for (const m of boxes.filter((b) => near.has(b.id)).sort((a, b) => left(a) - left(b))) {
    if (done.has(m.id)) continue;
    const ids = reach(m.id, near);
    ids.forEach((id) => done.add(id));
    parts.push(boxes.filter((b) => ids.has(b.id)));
  }
  for (const part of parts.slice(0, -1)) {
    // Where it breaks: the furthest machine of this part that feeds no other machine.
    const ends = part.filter((m) => { const down = reach(m.id, next); return !part.some((o) => o.id !== m.id && down.has(o.id)); });
    const end = (ends.length ? ends : part).reduce((a, b) => (left(b) > left(a) ? b : a));
    const count = parts.length === 2 ? "two" : String(parts.length);
    out.push({ code: "two_parts", message: `The line is in ${count} parts. It breaks after ${checkName(end)}.`, blocks: false, item_ids: [end.id] });
  }
  return out;
}

function missingChecks(d: Drawing, machines: readonly MachineRef[]): Check[] {
  const drawn = new Set(d.items.map((i) => i.machine_id));
  const missing = machines.filter((m) => !drawn.has(m.id));
  const one = (m: MachineRef, message: string): Check => ({ code: "not_placed", message, blocks: false, item_ids: [], machine_id: m.id });
  if (missing.length > 3) return [one(missing[0], `${missing.length} machines are not on the floor yet, starting with ${missing[0].name}`)];
  return missing.map((m) => one(m, `${m.name} is not on the floor yet`));
}

export const liveChecks = (d: Drawing, machines: readonly MachineRef[]): Check[] =>
  [...blockingChecks(d), ...flowChecks(d), ...missingChecks(d, machines)];

/** A top-left corner for a new machine near `at` (also a top-left corner), clear of the machines already there. */
export function freeSpot(d: Drawing, at: Point, size = 2000): Point {
  const taken = d.items.filter((i) => i.kind === "machine").map((i) => bounds(i.footprint));
  const fit = (p: Point): Point => [clamp(snap(p[0], 100), 0, d.width_mm - size), clamp(snap(p[1], 100), 0, d.depth_mm - size)];
  const clear = ([x, y]: Point) => !taken.some((b) => x < b.x + b.w + 200 && b.x < x + size + 200 && y < b.y + b.d + 200 && b.y < y + size + 200);
  const step = size + 500;
  for (let ring = 0; ring <= 12; ring++) {
    for (let j = -ring; j <= ring; j++) {
      for (let i = -ring; i <= ring; i++) {
        if (Math.max(Math.abs(i), Math.abs(j)) !== ring) continue;
        const p = fit([at[0] + i * step, at[1] + j * step]);
        if (clear(p)) return p;
      }
    }
  }
  return fit(at);
}

/** The point halfway along a link as it is drawn. */
export function linkMiddle(points: readonly Point[]): Point {
  const lengths = points.slice(1).map((p, i) => Math.hypot(p[0] - points[i][0], p[1] - points[i][1]));
  let left = lengths.reduce((a, b) => a + b, 0) / 2;
  for (const [i, len] of lengths.entries()) {
    if (left <= len && len > 0) return [points[i][0] + ((points[i + 1][0] - points[i][0]) * left) / len, points[i][1] + ((points[i + 1][1] - points[i][1]) * left) / len];
    left -= len;
  }
  return points[0];
}

/** The links a conveyor carries: those that join it, and those drawn over it. Picking the belt opens their settings. */
export function beltLinks(d: Drawing, id: string): Link[] {
  const it = d.items.find((i) => i.id === id);
  if (!it || it.kind !== "conveyor") return [];
  const carried = d.links.filter((l) => l.belt?.item_id === id);
  if (carried.length) return carried;
  const byId = new Map(d.items.map((i) => [i.id, i]));
  const own = local(it), about = it.footprint[0] as Point, box = bounds(own), slack = 300;
  return d.links.filter((l) => {
    if (l.belt) return false;
    if (l.from_item === id || l.to_item === id) return true;
    const a = byId.get(l.from_item), b = byId.get(l.to_item);
    if (!a || !b) return false;
    const [x, y] = turn(linkMiddle(linkPoints(l, a, b)), about, -it.rotation_deg);
    return x >= box.x - slack && x <= box.x + box.w + slack && y >= box.y - slack && y <= box.y + box.d + slack;
  });
}
