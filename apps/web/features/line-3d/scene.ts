/** Pure 3D maths for the line view (brief 312). Layout units are millimetres with x right and y down (brief 308); the
 *  scene is in metres with x right, z = the drawing's y (towards the viewer) and y up. No three.js in here. */
import type { Layout, LayoutItem } from "../line-map/types";

export type Vec3 = [number, number, number];
export type ViewName = "orbit" | "top" | "walk";
export interface Pose { position: Vec3; target: Vec3 }
export interface Floor { width: number; depth: number; centre: [number, number] }

export const EYE_M = 1.7;
export const FOV_DEG = 45;
const STEP_M = 0.6;
const TURN_RAD = (10 * Math.PI) / 180;

/** Used when the drawing gives no height (0): a label is left out, a zone stays a flat patch. */
const DEFAULT_HEIGHT_M: Record<string, number> = { machine: 2, conveyor: 0.9, wall: 3, zone: 0.02 };

export interface Block {
  id: string;
  kind: LayoutItem["kind"];
  machineId: string | null;
  /** The footprint in metres, [x, z] per corner. */
  ring: [number, number][];
  height: number;
  centre: [number, number];
  /** Extent along x and z. */
  size: [number, number];
  rotationDeg: number;
}

export function blocks(layout: Pick<Layout, "items">): Block[] {
  return layout.items.filter((i) => i.kind !== "label").map((i) => {
    const ring = i.footprint.map(([x, y]) => [x / 1000, y / 1000] as [number, number]);
    const xs = ring.map((p) => p[0]), zs = ring.map((p) => p[1]);
    const w = Math.max(...xs) - Math.min(...xs), d = Math.max(...zs) - Math.min(...zs);
    return {
      id: i.id, kind: i.kind, machineId: i.kind === "machine" ? i.machine_id : null, ring,
      height: i.kind !== "zone" && i.height_mm > 0 ? i.height_mm / 1000 : DEFAULT_HEIGHT_M[i.kind],
      centre: [Math.min(...xs) + w / 2, Math.min(...zs) + d / 2], size: [w, d], rotationDeg: i.rotation_deg,
    };
  });
}

export function floorOf(layout: { width_mm: number; depth_mm: number }): Floor {
  const width = layout.width_mm / 1000, depth = layout.depth_mm / 1000;
  return { width, depth, centre: [width / 2, depth / 2] };
}

/** Where the camera starts for each view, for a screen of this width over height. */
export function cameraFor(view: ViewName, floor: Floor, aspect: number): Pose {
  const [cx, cz] = floor.centre;
  const half = Math.tan((FOV_DEG * Math.PI) / 360);
  const safe = Math.max(0.1, aspect);
  if (view === "walk") return { position: [cx, EYE_M, floor.depth + 4], target: [cx, EYE_M, cz] };
  if (view === "top") {
    const height = Math.max(floor.depth / 2 / half, floor.width / 2 / (half * safe)) * 1.08;
    // A hair off the pole, so "up" on screen stays the drawing's top, as on the 2D map.
    return { position: [cx, height, cz + height * 1e-3], target: [cx, 0, cz] };
  }
  const dist = Math.max(floor.depth / 2 / half, floor.width / 2 / (half * safe)) * 1.15;
  return { position: [cx, dist * 0.65, cz + dist * 0.76], target: [cx, 0, cz] };
}

/** Walking at eye height: up and down step along the view, left and right turn. Null for any other key. */
export function walkStep({ position, target }: Pose, key: string): Pose | null {
  const dx = target[0] - position[0], dz = target[2] - position[2];
  if (key === "ArrowUp" || key === "ArrowDown") {
    const k = ((key === "ArrowUp" ? 1 : -1) * STEP_M) / (Math.hypot(dx, dz) || 1);
    const move = ([x, y, z]: Vec3): Vec3 => [x + dx * k, y, z + dz * k];
    return { position: move(position), target: move(target) };
  }
  if (key !== "ArrowLeft" && key !== "ArrowRight") return null;
  const a = key === "ArrowRight" ? TURN_RAD : -TURN_RAD;
  return {
    position,
    target: [position[0] + dx * Math.cos(a) - dz * Math.sin(a), target[1], position[2] + dx * Math.sin(a) + dz * Math.cos(a)],
  };
}

/** A machine's own 3D model (brief 314) in place of its box: scaled evenly to fit the footprint and height, standing on
 *  the floor in the footprint's middle. The model's units do not matter. */
export function fitModel(model: { min: Vec3; max: Vec3 }, block: { centre: [number, number]; size: [number, number]; height: number }): { scale: number; position: Vec3 } {
  const room = [block.size[0], block.height, block.size[1]];
  const ratios = room.flatMap((r, i) => (model.max[i] > model.min[i] ? [r / (model.max[i] - model.min[i])] : []));
  const scale = ratios.length ? Math.min(...ratios) : 1;
  const mid = (i: number) => (model.min[i] + model.max[i]) / 2;
  return { scale, position: [block.centre[0] - mid(0) * scale, 0 - model.min[1] * scale, block.centre[1] - mid(2) * scale] };
}

/** Pixels drawn per screen pixel: three quarters on a weak device; one on a tablet or a modest laptop, whose dense
 *  screen would otherwise cost twice the pixels; at most 1.5 anywhere. */
export function pixelRatio({ dpr, light, touch, memoryGb, cores }: {
  dpr: number; light: boolean; touch?: boolean; memoryGb?: number; cores?: number;
}): number {
  if (light) return 0.75;
  const modest = !!touch || (memoryGb ?? 8) <= 4 || (cores ?? 8) <= 4;
  return Math.min(dpr || 1, modest ? 1 : 1.5);
}

/** A model's rotation about y in radians: the machine's own rotation in the drawing plus the model's turn
 *  (brief 318), both clockwise seen from above. */
export function modelYaw(rotationDeg: number, turnDeg: number): number {
  return (-(rotationDeg + turnDeg) * Math.PI) / 180 || 0;
}

export interface LabelBox { x: number; y: number; w: number; h: number }

/** Keeps machine labels readable: one that would cover another moves up above it, lowest first. `x` is the label's
 *  middle and `y` its bottom edge, in px; the top of the view is a limit, so a very crowded line still overlaps there. */
export function unstack<T extends LabelBox>(labels: ReadonlyArray<T>, gap = 2): T[] {
  const placed: T[] = [];
  for (const label of [...labels].sort((a, b) => b.y - a.y || a.x - b.x)) {
    let y = label.y;
    for (let moved = true; moved; ) {
      moved = false;
      for (const other of placed) {
        const apart = Math.abs(other.x - label.x) >= (other.w + label.w) / 2 || y <= other.y - other.h || y - label.h >= other.y;
        if (!apart && other.y - other.h - gap >= label.h) { y = other.y - other.h - gap; moved = true; }
      }
    }
    placed.push({ ...label, y });
  }
  return placed;
}

/** A model's tip (brief 324) in radians, about its own x or z axis. */
export const quarter = (deg: number) => (deg * Math.PI) / 180;
