/** The 15 machine shapes of brief 338 seen from above: the same parts the 3D view builds, lowest first, in a unit square
 *  (x across the machine, y from the back to the front). Pure. */
import { PARTS } from "../line-3d/shapes";
import type { Shape } from "../machine-models/shape";

export interface Flat { round: boolean; x: number; y: number; w: number; h: number }

export function topView(shape: Shape | null): Flat[] {
  if (!shape) return [];
  const inside = (from: number, to: number) => [Math.max(0, from), Math.min(1, to)];
  return [...PARTS[shape]].sort((a, b) => a.at[1] + a.size[1] / 2 - (b.at[1] + b.size[1] / 2)).map((p) => {
    const [x0, x1] = inside(p.at[0] - p.size[0] / 2 + 0.5, p.at[0] + p.size[0] / 2 + 0.5);
    const [y0, y1] = inside(p.at[2] - p.size[2] / 2 + 0.5, p.at[2] + p.size[2] / 2 + 0.5);
    return { round: p.solid === "drum", x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
  });
}
