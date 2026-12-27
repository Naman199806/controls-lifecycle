/** Pure: where on a machine a person put a part (brief 342). A place is kept as shares of the machine's own box, so it
 *  stays on the machine when the drawing moves or turns it. A part has a place only if a person put it there. */
import type { Vec3 } from "./scene";
import type { Frame } from "./shapes";

/** x: -0.5 (left) to 0.5 (right); y: 0 (floor) to 1 (top); z: -0.5 (back) to 0.5 (front). */
export interface Local { x: number; y: number; z: number }

const clamp = (v: number, low: number, high: number) => Math.max(low, Math.min(high, v));

export function toLocal({ centre, width, depth, yaw }: Frame, height: number, [px, py, pz]: Vec3): Local {
  const dx = px - centre[0], dz = pz - centre[1], cos = Math.cos(yaw), sin = Math.sin(yaw);
  return { x: clamp((dx * cos - dz * sin) / (width || 1), -0.5, 0.5), y: clamp(py / (height || 1), 0, 1), z: clamp((dx * sin + dz * cos) / (depth || 1), -0.5, 0.5) };
}

export function toWorld({ centre, width, depth, yaw }: Frame, height: number, at: Local): Vec3 {
  const x = at.x * width, z = at.z * depth, cos = Math.cos(yaw), sin = Math.sin(yaw);
  return [centre[0] + x * cos + z * sin, at.y * height, centre[1] + z * cos - x * sin];
}

export function sideWords({ x, y, z }: Local): string {
  if (y >= 0.999) return "on top";
  const side = Math.abs(x) >= Math.abs(z) ? (x >= 0 ? "on the right side" : "on the left side") : z >= 0 ? "on the front" : "on the back";
  return `${side}${y < 0.25 ? ", low down" : y > 0.75 ? ", high up" : ""}`;
}

export function partList<S extends { catalog_number: string }, P extends { catalog_number: string }>(spares: ReadonlyArray<S>, places: ReadonlyArray<P>) {
  const order = (p: P) => {
    const at = spares.findIndex((s) => s.catalog_number === p.catalog_number);
    return at < 0 ? spares.length : at;
  };
  return {
    placed: [...places].sort((a, b) => order(a) - order(b)).map((p) => ({ ...p, spare: spares.find((s) => s.catalog_number === p.catalog_number) ?? null })),
    unplaced: spares.filter((s) => !places.some((p) => p.catalog_number === s.catalog_number)),
  };
}
