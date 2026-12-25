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

/** A model's tip (brief 324) in radians, about its own x or z axis. */
export const quarter = (deg: number) => (deg * Math.PI) / 180;

/** The camera over one part of the line (an area or one machine): the same look-down angle as the orbit view, close
 *  enough to read it and never closer than 6 m. */
export function focusPose(part: ReadonlyArray<Block>, aspect: number): Pose {
  const xs = part.flatMap((b) => b.ring.map((p) => p[0])), zs = part.flatMap((b) => b.ring.map((p) => p[1]));
  const cx = (Math.min(...xs) + Math.max(...xs)) / 2, cz = (Math.min(...zs) + Math.max(...zs)) / 2;
  const half = Math.tan((FOV_DEG * Math.PI) / 360);
  const wide = Math.max(...xs) - Math.min(...xs) + 4, deep = Math.max(...zs) - Math.min(...zs) + 6;
  const dist = Math.max(6, wide / 2 / (half * Math.max(0.1, aspect)), deep / 2 / half) * 1.1;
  return { position: [cx, dist * 0.65, cz + dist * 0.76], target: [cx, 0.8, cz] };
}

/** Where a point of the scene is on a picture of `size` px seen from `pose` (the camera stays upright). */
export function projectPoint({ position, target }: Pose, size: { width: number; height: number }, point: Vec3): { x: number; y: number; ahead: boolean; inView: boolean } {
  const sub = (a: Vec3, b: Vec3): Vec3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
  const dot = (a: Vec3, b: Vec3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const unit = (a: Vec3): Vec3 => { const n = Math.hypot(...a) || 1; return [a[0] / n, a[1] / n, a[2] / n]; };
  const ahead = unit(sub(target, position));
  const right = unit([-ahead[2], 0, ahead[0]]);
  const up: Vec3 = [right[1] * ahead[2] - right[2] * ahead[1], right[2] * ahead[0] - right[0] * ahead[2], right[0] * ahead[1] - right[1] * ahead[0]];
  const to = sub(point, position), depth = dot(to, ahead);
  const half = Math.tan((FOV_DEG * Math.PI) / 360) * Math.max(depth, 0.01);
  const nx = dot(to, right) / (half * (size.width / size.height)), ny = dot(to, up) / half;
  return { x: ((nx + 1) / 2) * size.width, y: ((1 - ny) / 2) * size.height, ahead: depth > 0, inView: depth > 0 && Math.abs(nx) <= 1 && Math.abs(ny) <= 1 };
}

/** The camera part of the way from one pose to another (a flight between places). */
export function tween(from: Pose, to: Pose, k: number): Pose {
  const mix = (a: Vec3, b: Vec3): Vec3 => [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k];
  return k >= 1 ? to : { position: mix(from.position, to.position), target: mix(from.target, to.target) };
}
