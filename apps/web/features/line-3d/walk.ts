/** Pure: walking the line without passing through anything that stands on it (brief 342). Keys, buttons, a drag and
 *  the wheel all walk through here. A step into something slides along its side or does not happen. */
import type { Layout } from "../line-map/types";
import { walkStep, type Pose } from "./scene";

export type Solid = ReadonlyArray<readonly [number, number]>;
/** A person's half width, metres. */
const RADIUS = 0.35;
/** The path is checked this often: less than the thinnest wall with a person on both sides. */
const CHECK_M = 0.15;
const SOLID_ZONES = ["column", "cabinet", "storage", "guard"];

export function solidsOf(layout: Pick<Layout, "items">): Solid[] {
  return layout.items.filter((i) => {
    const part = (i as { part?: string | null }).part ?? "";
    if (i.kind === "zone") return SOLID_ZONES.includes(part);
    return i.kind !== "label" && part !== "door" && part !== "aisle" && part !== "workplace";
  }).map((i) => i.footprint.map(([x, y]) => [x / 1000, y / 1000] as const));
}

function touches([px, pz]: readonly [number, number], ring: Solid): boolean {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [ax, az] = ring[i], [bx, bz] = ring[j];
    if (az > pz !== bz > pz && px < ((bx - ax) * (pz - az)) / (bz - az) + ax) inside = !inside;
    const dx = bx - ax, dz = bz - az;
    const k = Math.max(0, Math.min(1, ((px - ax) * dx + (pz - az) * dz) / (dx * dx + dz * dz || 1)));
    if (Math.hypot(px - ax - k * dx, pz - az - k * dz) < RADIUS) return true;
  }
  return inside;
}

export const inTheWay = (at: readonly [number, number], solids: ReadonlyArray<Solid>) => solids.some((s) => touches(at, s));

export function walkClear(pose: Pose, key: string, solids: ReadonlyArray<Solid>): Pose {
  const next = walkStep(pose, key);
  if (!next) return pose;
  const [x, y, z] = pose.position;
  const dx = next.position[0] - x, dz = next.position[2] - z;
  // Turning moves nothing; someone already inside (the camera was flown there) may walk out.
  if ((!dx && !dz) || inTheWay([x, z], solids)) return next;
  const free = (mx: number, mz: number) => {
    const n = Math.ceil(Math.hypot(mx, mz) / CHECK_M);
    return Array.from({ length: n }, (_, i) => (i + 1) / n).every((k) => !inTheWay([x + mx * k, z + mz * k], solids));
  };
  const moved = ([mx, mz]: [number, number]): Pose => ({
    position: [x + mx, y, z + mz], target: [pose.target[0] + mx, pose.target[1], pose.target[2] + mz],
  });
  const tries: [number, number][] = [[dx, dz], [dx, 0], [0, dz]];
  const way = tries.find(([mx, mz]) => (mx || mz) && free(mx, mz));
  return way ? moved(way) : pose;
}
