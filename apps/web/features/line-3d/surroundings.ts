/** What stands around the machines in the 3D view (brief 339), and nothing that is not in the data: walls, guarding,
 *  doors, columns and aisles come from the published layout (a wall or an area that says what it is by its own name) or
 *  from the lines of the imported floor plan. Conveyors follow their drawn footprint. Also here: the shadow a box casts,
 *  what stands in the way of the camera, and the looks (light, dark, high contrast). Metres, y up. No three.js. Pure. */
import type { components } from "@/lib/api/schema";
import type { Layout, LayoutItem } from "../line-map/types";
import type { Vec3 } from "./scene";

export type Point = [number, number];
export type SurroundKind = "wall" | "guard" | "door" | "column" | "aisle" | "cabinet" | "storage" | "workplace";
export interface Surround { kind: SurroundKind; points: Point[]; closed: boolean; height: number; itemId?: string }

export type Material = "wall" | "door" | "post" | "rail" | "mesh" | "line" | "belt" | "leg";
/** A box standing with its underside at `y`, its middle at x and z, turned `yaw` radians about the upright. */
export interface Box { x: number; y: number; z: number; w: number; h: number; d: number; yaw: number }
export type Piece = Box & { material: Material };

const HEIGHT: Record<SurroundKind, number> = { wall: 3, column: 3, door: 2.1, guard: 1.4, aisle: 0, cabinet: 2, storage: 2, workplace: 0 };
/** The longest piece of wall that fades by itself. */
const WALL_PIECE = 4;
const THICK = 0.15;
/** Corners read from a floor plan, walls first (the server draws them first): more would cost the frame budget. */
const MAX_PLAN_POINTS = 3000;

const NAMES: [SurroundKind, RegExp][] = [
  ["guard", /\b(guard|guards|guarding|fence|fencing)\b/i],
  ["door", /\b(door|doors|doorway)\b/i],
  ["column", /\b(column|columns|pillar)\b/i],
  ["aisle", /\b(aisle|walkway|gangway)\b/i],
];

export function surroundOf(item: Pick<LayoutItem, "kind" | "label"> & { part?: string | null }): SurroundKind | null {
  if (item.kind !== "wall" && item.kind !== "zone") return null;
  if (item.part) return item.part as SurroundKind;          // chosen from the floor list (brief 352): no name needed
  return NAMES.find(([, words]) => words.test(item.label))?.[0] ?? (item.kind === "wall" ? "wall" : null);
}

export function layoutSurrounds(layout: Pick<Layout, "items">): Surround[] {
  return layout.items.flatMap((item) => {
    const kind = surroundOf(item);
    if (!kind) return [];
    const drawn = item.height_mm / 1000;
    // The editor gives every drawn wall 3 m, so that height says nothing about a fence.
    const height = kind === "aisle" || kind === "workplace" ? 0 : kind === "guard" ? (drawn > 0 && drawn < HEIGHT.wall ? drawn : HEIGHT.guard) : drawn || HEIGHT[kind];
    return [{ kind, closed: true, height, itemId: item.id, points: item.footprint.map(([x, y]): Point => [x / 1000, y / 1000]) }];
  });
}

/** The walls, columns, doors, aisles and guards of the drawing behind the layout (brief 317): the paths the server
 *  marked by the DXF layer they were on. Placed as the 2D map places the picture. */
export function planSurrounds(svg: string, at: Pick<components["schemas"]["LineLayoutBackgroundBody"], "x_mm" | "y_mm" | "rotation_deg" | "mm_per_unit">): Surround[] {
  const turn = (at.rotation_deg * Math.PI) / 180, cos = Math.cos(turn), sin = Math.sin(turn);
  const out: Surround[] = [];
  let corners = 0;
  for (const [, tag] of svg.matchAll(/<path\b([^>]*)>/g)) {
    const kind = /\bclass="(wall|column|door|aisle|guard)"/.exec(tag)?.[1] as SurroundKind | undefined;
    const d = /\bd="M([0-9. -]+)(Z?)"/.exec(tag);
    if (!kind || !d) continue;
    const n = d[1].trim().split(/\s+/).map(Number);
    if (n.length < 4 || n.length % 2 || n.some((v) => !Number.isFinite(v))) continue;
    corners += n.length / 2;
    if (corners > MAX_PLAN_POINTS) break;
    const points: Point[] = [];
    for (let i = 0; i < n.length; i += 2) {
      const x = n[i] * at.mm_per_unit, y = n[i + 1] * at.mm_per_unit;
      points.push([(at.x_mm + x * cos - y * sin) / 1000, (at.y_mm + x * sin + y * cos) / 1000]);
    }
    out.push({ kind, points, closed: d[2] === "Z", height: HEIGHT[kind] });
  }
  return out;
}

const dist = (a: Point, b: Point) => Math.hypot(b[0] - a[0], b[1] - a[1]);
const mid = (a: Point, b: Point): Point => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
const lerp = (a: Point, b: Point, k: number): Point => [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k];

/** A box along the run from a to b, `side` metres off to one side of it. */
function along(a: Point, b: Point, material: Material, y: number, h: number, thick: number, side = 0): Piece {
  const length = dist(a, b), ux = (b[0] - a[0]) / (length || 1), uz = (b[1] - a[1]) / (length || 1);
  const [x, z] = mid(a, b);
  return { material, x: x - uz * side, y, z: z + ux * side, w: length, h, d: thick, yaw: -Math.atan2(uz, ux) || 0 };
}
const sides = (points: Point[], closed: boolean): [Point, Point][] =>
  points.slice(closed ? 0 : 1).map((p, i) => [points[closed ? (i + points.length - 1) % points.length : i], p]);
const cut = (a: Point, b: Point, longest: number): [Point, Point][] => {
  const n = Math.max(1, Math.ceil(dist(a, b) / longest - 1e-9));
  return Array.from({ length: n }, (_, i) => [lerp(a, b, i / n), lerp(a, b, (i + 1) / n)]);
};
/** A four-cornered footprint as the run down its longer middle line, and how wide it is. Null when it is no rectangle. */
function spine(points: Point[]): { path: [Point, Point]; width: number } | null {
  if (points.length !== 4) return null;
  const [a, b, c, d] = points;
  if (Math.abs(dist(a, c) - dist(b, d)) > 0.01) return null;
  return dist(a, b) >= dist(b, c)
    ? { path: [mid(d, a), mid(b, c)], width: dist(b, c) }
    : { path: [mid(a, b), mid(c, d)], width: dist(a, b) };
}

export function surroundPieces({ kind, points, closed, height }: Surround): Piece[] {
  const rect = closed ? spine(points) : null;
  const runs = rect ? [rect.path] : sides(points, closed);
  const thick = rect ? rect.width : THICK;
  if (kind === "aisle") return sides(points, closed).map(([a, b]) => along(a, b, "line", 0, 0.012, 0.1));
  if (kind === "wall") return runs.flatMap(([a, b]) => cut(a, b, WALL_PIECE).map(([p, q]) => along(p, q, "wall", 0, height, thick)));
  if (kind === "guard") {
    // A guarded area is fenced along its outline; a thin drawn guard is one run.
    const fence = rect && rect.width <= 0.5 ? [rect.path] : sides(points, closed);
    return fence.flatMap(([a, b]) => cut(a, b, 2).flatMap(([p, q]) => [
      along(p, p.map((v, i) => v + ((q[i] - v) * 0.06) / (dist(p, q) || 1)) as Point, "post", 0, height, 0.06),
      along(p, q, "rail", height - 0.06, 0.06, 0.04),
      along(p, q, "rail", 0.15, 0.04, 0.04),
      along(p, q, "mesh", 0.19, height - 0.25, 0.01),
    ]));
  }
  if (kind === "workplace") return sides(points, closed).map(([a, b]) => along(a, b, "line", 0, 0.012, 0.08));
  if (kind === "storage") {
    // Racking: a post at each corner and three shelves.
    return [
      ...points.map(([x, z]): Piece => ({ material: "post", x, y: 0, z, w: 0.08, h: height, d: 0.08, yaw: 0 })),
      ...(rect ? [0.1, height / 2, height - 0.05].map((y) => along(...rect.path, "rail", y, 0.05, rect.width)) : []),
    ];
  }
  if (kind === "cabinet") return runs.map(([a, b]) => along(a, b, "door", 0, height, thick));
  if (kind === "column") {
    const xs = points.map((p) => p[0]), zs = points.map((p) => p[1]);
    const w = Math.max(...xs) - Math.min(...xs), d = Math.max(...zs) - Math.min(...zs);
    return [{ material: "wall", x: Math.min(...xs) + w / 2, y: 0, z: Math.min(...zs) + d / 2, w: Math.max(w, THICK), h: height, d: Math.max(d, THICK), yaw: 0 }];
  }
  // A door as drawn: the straight leaf stands, the swing arc (many points) is a line on the floor.
  if (rect) return [along(...rect.path, "door", 0, height, Math.min(thick, 0.3))];
  if (points.length === 2) return [along(points[0], points[1], "door", 0, height, 0.05)];
  return sides(points, closed).map(([a, b]) => along(a, b, "line", 0, 0.012, 0.03));
}

export interface Belt { path: Point[]; width: number; height: number; itemId?: string }

/** Each conveyor's centre line. The footprint is a rectangle, or (from the floor plan import) a band: out along one
 *  side of the drawn line and back along the other. Anything else runs along its longer side. */
export function belts(layout: Pick<Layout, "items">): Belt[] {
  return drawnBelts(layout).map((b) => ({ ...b, width: whole(b.width), path: b.path.map(([x, z]): Point => [whole(x), whole(z)]) }));
}

/** To the millimetre the drawing is stored in. */
const whole = (metres: number) => Math.round(metres * 1000) / 1000;

function drawnBelts(layout: Pick<Layout, "items">): Belt[] {
  return layout.items.filter((i) => i.kind === "conveyor").map((item) => {
    const ring = item.footprint.map(([x, y]): Point => [x / 1000, y / 1000]);
    const belt = { height: item.height_mm > 0 ? item.height_mm / 1000 : 0.9, itemId: item.id };
    const rect = spine(ring);
    if (rect) return { ...belt, path: rect.path, width: rect.width };
    const half = ring.length / 2;
    if (Number.isInteger(half) && half > 2) {
      const widths = Array.from({ length: half }, (_, i) => dist(ring[i], ring[ring.length - 1 - i]));
      const width = Math.min(...widths);
      // A mitred corner is at most twice the width of a straight end.
      if (width > 0 && Math.max(...widths) <= width * 2.01) {
        return { ...belt, width, path: Array.from({ length: half }, (_, i) => mid(ring[i], ring[ring.length - 1 - i])) };
      }
    }
    const xs = ring.map((p) => p[0]), zs = ring.map((p) => p[1]);
    const [x0, x1, z0, z1] = [Math.min(...xs), Math.max(...xs), Math.min(...zs), Math.max(...zs)];
    const acrossX = x1 - x0 >= z1 - z0, width = acrossX ? z1 - z0 : x1 - x0;
    return { ...belt, width, path: acrossX ? [[x0, (z0 + z1) / 2], [x1, (z0 + z1) / 2]] : [[(x0 + x1) / 2, z0], [(x0 + x1) / 2, z1]] };
  });
}

/** Belt, a rail each side, and pairs of legs to the floor at most 1.5 m apart. The rails' top is just over the height. */
export function beltPieces({ path, width, height }: Belt): Piece[] {
  const wide = Math.max(0.2, width), off = wide / 2 - 0.03;
  return path.slice(1).flatMap((b, i) => {
    const a = path[i];
    if (dist(a, b) < 0.01) return [];
    const stations = Math.max(2, Math.ceil(dist(a, b) / 1.5) + 1);
    const inset = Math.min(0.15, dist(a, b) / 4) / dist(a, b);
    const legs = Array.from({ length: stations }, (_, n) => {
      const k = inset + (n / (stations - 1)) * (1 - 2 * inset);
      const p = lerp(a, b, k), q = lerp(a, b, k + 0.06 / dist(a, b));
      return [off, -off].map((side) => along(p, q, "leg", 0, Math.max(0.05, height - 0.1), 0.06, side));
    }).flat();
    return [
      along(a, b, "belt", height - 0.1, 0.1, wide - 0.12),
      ...[off, -off].map((side) => along(a, b, "rail", height - 0.12, 0.2, 0.06, side)),
      ...legs,
    ];
  });
}

export function cornersOf({ x, z, w, d, yaw }: Box): Point[] {
  const cos = Math.cos(yaw), sin = Math.sin(yaw);
  return ([[-1, -1], [1, -1], [1, 1], [-1, 1]] as const)
    .map(([i, j]) => [x + (i * w * cos + j * d * sin) / 2, z + (j * d * cos - i * w * sin) / 2]);
}

/** Where the light comes from (the sun of the scene), as the way a shadow moves per metre of height. */
export const SHADOW_PER_M: Point = [-0.3, -0.45];

function hull(points: Point[]): Point[] {
  const sorted = [...points].sort((p, q) => p[0] - q[0] || p[1] - q[1]);
  const turn = (o: Point, a: Point, b: Point) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const half = (list: Point[]) => {
    const out: Point[] = [];
    for (const p of list) {
      while (out.length > 1 && turn(out[out.length - 2], out[out.length - 1], p) <= 0) out.pop();
      out.push(p);
    }
    return out.slice(0, -1);
  };
  return [...half(sorted), ...half(sorted.reverse())];
}

/** The floor a box shades: its footprint moved by its underside's and its top's height, and all between. */
export function shadowOf(box: Box): Point[] {
  const ring = cornersOf(box);
  return hull([box.y, box.y + box.h].flatMap((h) => ring.map(([x, z]): Point => [x + SHADOW_PER_M[0] * h, z + SHADOW_PER_M[1] * h])));
}

/** Does the straight line from the camera to the thing looked at pass through this box? */
export function blocksSight(camera: Vec3, target: Vec3, box: Box): boolean {
  const cos = Math.cos(box.yaw), sin = Math.sin(box.yaw);
  const own = ([x, y, z]: Vec3): Vec3 => [(x - box.x) * cos - (z - box.z) * sin, y - box.y - box.h / 2, (x - box.x) * sin + (z - box.z) * cos];
  const from = own(camera), to = own(target), half = [box.w / 2, box.h / 2, box.d / 2];
  if (to.every((v, i) => Math.abs(v) <= half[i])) return false; // what holds the point looked at is not in its way
  let near = 0, far = 0.98;
  for (let i = 0; i < 3; i++) {
    const step = to[i] - from[i];
    if (Math.abs(step) < 1e-9) {
      if (Math.abs(from[i]) > half[i]) return false;
      continue;
    }
    const a = (-half[i] - from[i]) / step, b = (half[i] - from[i]) / step;
    near = Math.max(near, Math.min(a, b));
    far = Math.min(far, Math.max(a, b));
    if (near > far) return false;
  }
  return true;
}

export type LookName = "light" | "dark" | "contrast";
export interface Look {
  floor: number; joint: number; speck: number; shadow: number;
  body: number; steel: number; dark: number; wall: number; door: number; belt: number; rail: number; line: number; model: number;
}
export const LOOKS: Record<LookName, Look> = {
  light: { floor: 0xc3c7ca, joint: 0xaeb3b8, speck: 0x9ba1a7, shadow: 0.3, body: 0xd3d9de, steel: 0x98a4ae, dark: 0x46525e, wall: 0xaab1b9, door: 0x7d8894, belt: 0x39424b, rail: 0x8b97a2, line: 0xd9a514, model: 0x8c949e },
  dark: { floor: 0x262c33, joint: 0x1c2127, speck: 0x3a424b, shadow: 0.5, body: 0x9aa5b0, steel: 0x74808b, dark: 0x3d4853, wall: 0x56616d, door: 0x6b7684, belt: 0x11161b, rail: 0x78848f, line: 0xc8961a, model: 0x7b848e },
  contrast: { floor: 0x000000, joint: 0x262626, speck: 0x161616, shadow: 0, body: 0xffffff, steel: 0xd0d0d0, dark: 0x8a8a8a, wall: 0xb4b4b4, door: 0xe0e0e0, belt: 0x5c5c5c, rail: 0xffffff, line: 0xffd000, model: 0xe0e0e0 },
};

export const isLook = (value: unknown): value is LookName => value === "light" || value === "dark" || value === "contrast";
/** ?look= (a floor TV's bookmark) wins, then what the person last chose, then the device's light or dark. */
export function lookOf(address: string | null, saved: string | null, prefersDark: boolean): LookName {
  return isLook(address) ? address : isLook(saved) ? saved : prefersDark ? "dark" : "light";
}

export function contrastOf(a: number, b: number): number {
  const lum = (c: number) => [16, 8, 0].map((s) => ((c >> s) & 255) / 255)
    .map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
    .reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}
