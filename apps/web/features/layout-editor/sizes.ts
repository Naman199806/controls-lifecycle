/**
 * Brief 352: machines with their real size, pure and unit-tested. The server decides which size a machine starts at
 * (`rules.machine_sizes`); here it is put on the floor with its source, a guess stays a guess until a person sizes or
 * confirms it, and floor parts (column, door, aisle ...) and service space are added. Millimetres.
 */
import type { components } from "../../lib/api/schema";
import { bounds, itemSize, overlapArea, type Check, type MachineRef } from "./logic";
import type { Drawing, Item, Part, Point, SizeSource } from "./types";
import { formatLength, type Unit } from "./units";

export type MachineSize = components["schemas"]["MachineSizeOut"];

export const SOURCE_LABEL: Record<SizeSource, string> = {
  model: "3D model", data_sheet: "data sheet", same_model: "same model", guess: "guess",
  set: "set by a person", confirmed: "confirmed by a person",
};

export const sizeLine = (s: MachineSize, unit: Unit) =>
  `${formatLength(s.width_mm, unit)} × ${formatLength(s.depth_mm, unit)} · ${SOURCE_LABEL[s.source]}`;

const clamp = (v: number, hi: number) => Math.min(Math.max(v, 0), Math.max(0, hi));
const rect = (x: number, y: number, w: number, d: number): Point[] => [[x, y], [x + w, y], [x + w, y + d], [x, y + d]];

/** Put a machine on the floor at its best known size, its top-left corner near `at`. */
export function placeSized(d: Drawing, id: string, machine: MachineRef, at: Point, size: MachineSize): Drawing {
  if (d.items.some((i) => i.machine_id === machine.id)) return d;
  const w = size.width_mm, depth = size.depth_mm;
  const item: Item = {
    id, kind: "machine", machine_id: machine.id, label: machine.name, height_mm: size.height_mm, rotation_deg: 0, z: 2,
    footprint: rect(clamp(at[0], d.width_mm - w), clamp(at[1], d.depth_mm - depth), w, depth),
    size_source: size.source, size_note: size.note,
  };
  return { ...d, items: [...d.items, item] };
}

const GAP_MM = 1000, EDGE_MM = 1000;

/** All of them in a row under what is drawn, in the order given, wrapping at the floor's edge and making the floor
 *  deeper (or wider) when they do not fit. For a person to arrange. */
export function placeAll(d: Drawing, machines: readonly MachineRef[], sizes: ReadonlyMap<string, MachineSize>,
  newId: () => string, fallback?: (m: MachineRef) => MachineSize | undefined): Drawing {
  const todo = machines.filter((m) => !d.items.some((i) => i.machine_id === m.id))
    .flatMap((m) => { const size = sizes.get(m.id) ?? fallback?.(m); return size ? [{ m, size }] : []; });
  if (!todo.length) return d;
  const width = Math.max(d.width_mm, ...todo.map((t) => t.size.width_mm + EDGE_MM * 2));
  let x = EDGE_MM, y = d.items.length ? Math.max(...d.items.map((i) => { const b = bounds(i.footprint); return b.y + b.d; })) + GAP_MM : EDGE_MM;
  let tallest = 0;
  const spots = todo.map(({ size }) => {
    if (x > EDGE_MM && x + size.width_mm + EDGE_MM > width) { x = EDGE_MM; y += tallest + GAP_MM; tallest = 0; }
    const at: Point = [x, y];
    x += size.width_mm + GAP_MM;
    tallest = Math.max(tallest, size.depth_mm);
    return at;
  });
  let out: Drawing = { ...d, width_mm: width, depth_mm: Math.max(d.depth_mm, y + tallest + EDGE_MM) };
  todo.forEach(({ m, size }, n) => { out = placeSized(out, newId(), m, spots[n], size); });
  return out;
}

/** What can be put on the floor besides machines: an ordinary wall or area that says what it is. */
export const PARTS: Record<Part, { name: string; kind: "wall" | "zone"; w: number; d: number; h: number; z: number }> = {
  column: { name: "Column", kind: "wall", w: 400, d: 400, h: 4000, z: 0 },
  door: { name: "Door", kind: "wall", w: 1200, d: 200, h: 2100, z: 1 },
  aisle: { name: "Aisle", kind: "zone", w: 6000, d: 1500, h: 0, z: -9 },
  guard: { name: "Guarding", kind: "zone", w: 4000, d: 3000, h: 1400, z: -8 },
  workplace: { name: "Work place", kind: "zone", w: 900, d: 900, h: 0, z: -7 },
  cabinet: { name: "Cabinet", kind: "wall", w: 1200, d: 600, h: 2000, z: 1 },
  storage: { name: "Storage", kind: "zone", w: 2400, d: 1200, h: 2000, z: -6 },
};

export function addPart(d: Drawing, id: string, part: Part, at: Point): Drawing {
  const p = PARTS[part];
  const n = d.items.filter((i) => i.part === part).length + 1;
  const item: Item = {
    id, kind: p.kind, part, machine_id: null, label: `${p.name} ${n}`, height_mm: p.h, rotation_deg: 0, z: p.z,
    footprint: rect(clamp(at[0], d.width_mm - p.w), clamp(at[1], d.depth_mm - p.d), p.w, p.d),
  };
  return { ...d, items: [...d.items, item] };
}

/** Whatever changed a machine's own width or depth (a handle, a typed number), a person did: the size is theirs now.
 *  Moving and turning keep the source. The same drawing comes back when no size changed. */
export function markSized(before: Drawing, after: Drawing): Drawing {
  if (before === after) return after;
  const old = new Map(before.items.map((i) => [i.id, i]));
  let changed = false;
  const items = after.items.map((i) => {
    const was = old.get(i.id);
    if (!was || was === i || i.kind !== "machine" || was.machine_id !== i.machine_id || i.size_source === "set") return i;
    const a = itemSize(was), b = itemSize(i);
    if (Math.abs(a.w - b.w) <= 1 && Math.abs(a.d - b.d) <= 1) return i;
    changed = true;
    return { ...i, size_source: "set" as const, size_note: "" };
  });
  return changed ? { ...after, items } : after;
}

export function confirmSize(d: Drawing, id: string): Drawing {
  if (!d.items.some((i) => i.id === id && i.size_source === "guess")) return d;
  return { ...d, items: d.items.map((i) => (i.id === id ? { ...i, size_source: "confirmed" as const, size_note: "" } : i)) };
}

export const guesses = (d: Drawing): Item[] => d.items.filter((i) => i.kind === "machine" && i.size_source === "guess");
export const guessText = (n: number) => (n === 1 ? "1 size is a guess" : `${n} sizes are guesses`);

/** The footprint grown by `by` on every side, along the item's own sides. */
export function grown(it: Item, by: number): Point[] {
  const p = it.footprint as Point[];
  const a = (it.rotation_deg * Math.PI) / 180, cos = Math.cos(a), sin = Math.sin(a);
  const turn = ([x, y]: Point, s: 1 | -1): Point => [x * cos - y * sin * s, x * sin * s + y * cos];
  const local = p.map((q) => turn(q, -1));
  const b = bounds(local);
  return rect(b.x - by, b.y - by, b.w + by * 2, b.d + by * 2).map((q) => turn(q, 1));
}

/** Something solid inside a machine's service space is worth a look; it never stops publishing. */
export function clearChecks(d: Drawing): Check[] {
  const solid = d.items.filter((i) => i.kind === "machine" || i.kind === "wall");
  return d.items.filter((i) => i.kind === "machine" && (i.clear_mm ?? 0) > 0).flatMap((m) => {
    const space = grown(m, m.clear_mm!);
    return solid.filter((o) => o.id !== m.id && overlapArea(space, o.footprint as Point[]) > 100).map((o): Check => ({
      code: "clearance", blocks: false, item_ids: [o.id, m.id],
      message: `${o.label || o.kind} is in the service space of ${m.label || "a machine"}`,
    }));
  });
}
