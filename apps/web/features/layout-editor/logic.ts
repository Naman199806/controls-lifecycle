/**
 * Brief 311: the editor's rules, pure and unit-tested. Everything is in millimetres. Footprint points are as drawn (307):
 * `rotation_deg` is already applied to them, so turning an item turns its points, and sizing it works in its own frame
 * (turned back by that angle). Every change returns a new drawing, or the same one when nothing changed.
 */
import type { Drawing, Item, Kind, Layout, Link, Point, Version } from "./types";

export const GRIDS = [0, 50, 100, 250, 500, 1000];
export const MIN_SIZE_MM = 100;
export const CONVEYOR_WIDTH_MM = 500;
const HISTORY_LIMIT = 200;

export const snap = (v: number, grid: number): number => (grid > 0 ? Math.round(v / grid) * grid : Math.round(v));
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

function turn(p: Point, about: Point, deg: number): Point {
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
    items: v.items.map(({ machine_name: _name, ...i }) => ({ ...i, kind: i.kind as Kind, machine_id: i.machine_id ?? null })),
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
function reshape(d: Drawing, id: string, footprint: Point[], patch: Partial<Item> = {}): Drawing {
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
  if (!it) return d;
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
  if (!it || delta % 360 === 0) return d;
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
  if (!it) return d;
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
  if (kind === "conveyor") {
    if (Math.hypot(b[0] - a[0], b[1] - a[1]) < MIN_SIZE_MM * 2) return d;
    shape = conveyorFootprint(a, b, CONVEYOR_WIDTH_MM);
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

export function removeItem(d: Drawing, id: string): Drawing {
  if (!d.items.some((i) => i.id === id)) return d;
  return { ...d, items: d.items.filter((i) => i.id !== id), links: d.links.filter((l) => l.from_item !== id && l.to_item !== id) };
}

export function addLink(d: Drawing, id: string, from: string, to: string): Drawing {
  if (from === to || d.links.some((l) => l.from_item === from && l.to_item === to)) return d;
  return { ...d, links: [...d.links, { id, from_item: from, to_item: to, kind: "product", buffer_units: null, path: [] }] };
}

export function updateLink(d: Drawing, id: string, patch: Partial<Link>): Drawing {
  return { ...d, links: d.links.map((l) => (l.id === id ? { ...l, ...patch } : l)) };
}

export const removeLink = (d: Drawing, id: string): Drawing => ({ ...d, links: d.links.filter((l) => l.id !== id) });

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
