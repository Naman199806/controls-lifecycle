/** The machine shapes of the 3D line view (brief 338): a few simple parts each, described in a unit space so they fit
 *  any footprint and height. x runs across the machine (-0.5 to 0.5), y up from the floor (0 to 1), z front to back
 *  (the front, +z, is the bottom edge of the floor plan). No three.js and no downloaded models. Pure. */
import type { Shape } from "../machine-models/shape";

export type Tone = "body" | "steel" | "dark";
export interface Part {
  /** "drum" stands upright; "roll" lies front to back. */
  solid: "box" | "drum" | "roll";
  tone: Tone;
  at: [number, number, number];
  size: [number, number, number];
  /** Radians about the front-to-back axis. */
  tilt?: number;
}

type V = [number, number, number];
const part = (solid: Part["solid"]) => (tone: Tone, at: V, size: V, tilt?: number): Part => ({ solid, tone, at, size, tilt });
const box = part("box"), drum = part("drum"), roll = part("roll");
/** The same part at the four corners. */
const legs = (tone: Tone, x: number, z: number, y: number, size: V) =>
  [[x, z], [-x, z], [x, -z], [-x, -z]].map(([px, pz]) => box(tone, [px, y, pz], size));

export const PARTS: Record<Shape, Part[]> = {
  filler: [
    box("steel", [0, 0.14, 0], [1, 0.28, 1]),
    drum("dark", [0, 0.34, 0], [0.78, 0.12, 0.78]),
    drum("steel", [0, 0.55, 0], [0.18, 0.3, 0.18]),
    drum("body", [0, 0.82, 0], [0.62, 0.3, 0.62]),
    drum("steel", [0, 0.99, 0], [0.16, 0.02, 0.16]),
    ...legs("body", 0.44, 0.44, 0.49, [0.07, 0.42, 0.07]),
  ],
  press: [
    box("dark", [0, 0.2, 0], [1, 0.4, 0.9]),
    box("body", [-0.38, 0.6, 0], [0.22, 0.4, 0.8]),
    box("body", [0.38, 0.6, 0], [0.22, 0.4, 0.8]),
    box("body", [0, 0.89, 0], [1, 0.22, 0.9]),
    drum("steel", [0, 0.68, 0], [0.24, 0.2, 0.24]),
    box("steel", [0, 0.45, 0], [0.45, 0.1, 0.5]),
  ],
  labeller: [
    box("body", [0, 0.25, -0.1], [0.9, 0.5, 0.6]),
    box("steel", [0, 0.66, -0.1], [0.12, 0.32, 0.12]),
    roll("steel", [-0.26, 0.77, 0.08], [0.42, 0.42, 0.12]),
    roll("dark", [-0.26, 0.77, 0.16], [0.12, 0.12, 0.06]),
    roll("steel", [0.26, 0.77, 0.08], [0.42, 0.42, 0.12]),
    roll("dark", [0.26, 0.77, 0.16], [0.12, 0.12, 0.06]),
    box("dark", [0, 0.4, 0.32], [0.2, 0.18, 0.24]),
  ],
  robot: [
    drum("dark", [0, 0.06, 0], [0.7, 0.12, 0.7]),
    drum("body", [0, 0.2, 0], [0.46, 0.16, 0.46]),
    box("body", [-0.07, 0.52, 0], [0.15, 0.52, 0.18], 0.35),
    drum("dark", [-0.16, 0.76, 0], [0.18, 0.14, 0.2]),
    box("body", [0.09, 0.82, 0], [0.54, 0.13, 0.15], -0.15),
    box("dark", [0.37, 0.7, 0], [0.13, 0.22, 0.15]),
    box("steel", [0.37, 0.56, 0], [0.22, 0.06, 0.2]),
  ],
  cnc: [
    box("body", [0, 0.46, -0.04], [1, 0.92, 0.84]),
    box("dark", [-0.12, 0.55, 0.385], [0.52, 0.42, 0.02]),
    box("steel", [-0.12, 0.28, 0.39], [0.6, 0.04, 0.03]),
    box("steel", [0.36, 0.56, 0.42], [0.2, 0.5, 0.1]),
    box("dark", [0.36, 0.68, 0.48], [0.13, 0.18, 0.02]),
    box("steel", [0, 0.95, -0.04], [0.8, 0.06, 0.66]),
  ],
  oven: [
    box("dark", [0, 0.32, 0], [1, 0.08, 0.62]),
    box("body", [0, 0.62, 0], [0.7, 0.54, 0.92]),
    box("dark", [-0.36, 0.48, 0], [0.03, 0.24, 0.64]),
    box("dark", [0.36, 0.48, 0], [0.03, 0.24, 0.64]),
    drum("steel", [0.14, 0.94, 0], [0.12, 0.12, 0.24]),
    ...legs("steel", 0.44, 0.24, 0.14, [0.05, 0.28, 0.08]),
  ],
  tank: [
    drum("body", [0, 0.53, 0], [0.92, 0.74, 0.92]),
    drum("steel", [0, 0.34, 0], [0.96, 0.04, 0.96]),
    drum("steel", [0, 0.74, 0], [0.96, 0.04, 0.96]),
    drum("steel", [0, 0.93, 0], [0.72, 0.06, 0.72]),
    drum("dark", [0.18, 0.98, 0], [0.14, 0.04, 0.14]),
    ...legs("dark", 0.26, 0.26, 0.09, [0.08, 0.18, 0.08]),
  ],
  conveyor: [
    box("dark", [0, 0.72, 0], [1, 0.1, 0.56]),
    box("steel", [0, 0.79, 0.32], [1, 0.1, 0.06]),
    box("steel", [0, 0.79, -0.32], [1, 0.1, 0.06]),
    roll("steel", [-0.45, 0.72, 0], [0.08, 0.14, 0.66]),
    roll("steel", [0.45, 0.72, 0], [0.08, 0.14, 0.66]),
    box("body", [-0.2, 0.885, 0], [0.16, 0.23, 0.34]),
    box("body", [0.22, 0.885, 0], [0.16, 0.23, 0.34]),
    ...legs("steel", 0.4, 0.24, 0.335, [0.04, 0.67, 0.06]),
  ],
  table: [
    box("body", [0, 0.92, 0], [1, 0.1, 1]),
    box("steel", [0, 0.985, -0.47], [1, 0.03, 0.06]),
    box("steel", [0, 0.3, 0], [0.86, 0.05, 0.86]),
    ...legs("dark", 0.43, 0.43, 0.435, [0.07, 0.87, 0.07]),
  ],
  gate: [
    box("dark", [0, 0.36, 0], [1, 0.08, 0.44]),
    box("steel", [-0.4, 0.16, 0], [0.06, 0.32, 0.36]),
    box("steel", [0.4, 0.16, 0], [0.06, 0.32, 0.36]),
    box("body", [0, 0.48, 0.34], [0.26, 0.96, 0.14]),
    box("body", [0, 0.48, -0.34], [0.26, 0.96, 0.14]),
    box("body", [0, 0.9, 0], [0.3, 0.2, 0.82]),
    box("dark", [0, 0.77, 0], [0.16, 0.06, 0.24]),
  ],
  case_packer: [
    box("body", [-0.14, 0.4, 0], [0.72, 0.8, 0.86]),
    box("dark", [-0.14, 0.52, 0.44], [0.5, 0.34, 0.02]),
    box("steel", [-0.14, 0.84, 0], [0.6, 0.08, 0.7]),
    box("steel", [0.28, 0.72, 0], [0.22, 0.5, 0.5], 0.35),
    box("dark", [0.35, 0.24, 0], [0.3, 0.08, 0.42]),
    box("body", [0.37, 0.37, 0], [0.18, 0.18, 0.26]),
  ],
  palletizer: [
    ...legs("steel", 0.45, 0.45, 0.5, [0.07, 1, 0.07]),
    box("steel", [0, 0.96, 0.45], [0.96, 0.07, 0.07]),
    box("steel", [0, 0.96, -0.45], [0.96, 0.07, 0.07]),
    box("dark", [0, 0.86, 0], [0.14, 0.1, 0.96]),
    box("dark", [0, 0.68, 0], [0.4, 0.1, 0.4]),
    drum("steel", [0, 0.77, 0], [0.08, 0.1, 0.08]),
    box("dark", [0, 0.04, 0], [0.7, 0.08, 0.7]),
    box("body", [0, 0.25, 0], [0.62, 0.34, 0.62]),
  ],
  wrapper: [
    drum("dark", [-0.14, 0.05, 0], [0.72, 0.1, 0.72]),
    box("body", [-0.14, 0.4, 0], [0.44, 0.6, 0.44]),
    box("steel", [0.38, 0.5, 0], [0.14, 1, 0.18]),
    box("dark", [0.27, 0.52, 0], [0.1, 0.3, 0.22]),
    box("steel", [0.14, 0.95, 0], [0.6, 0.08, 0.1]),
    drum("steel", [-0.14, 0.86, 0], [0.24, 0.1, 0.24]),
  ],
  cabinet: [
    box("dark", [0, 0.04, 0], [0.98, 0.08, 0.64]),
    box("body", [0, 0.54, 0], [0.94, 0.92, 0.6]),
    box("dark", [0, 0.54, 0.305], [0.015, 0.84, 0.01]),
    box("dark", [-0.24, 0.76, 0.31], [0.26, 0.14, 0.01]),
    box("dark", [-0.06, 0.54, 0.32], [0.025, 0.14, 0.03]),
    box("dark", [0.06, 0.54, 0.32], [0.025, 0.14, 0.03]),
  ],
  generic: [
    box("dark", [0, 0.06, 0], [0.96, 0.12, 0.88]),
    box("body", [0, 0.44, 0], [0.84, 0.64, 0.76]),
    box("steel", [-0.12, 0.88, 0], [0.5, 0.24, 0.56]),
    box("dark", [0.2, 0.52, 0.39], [0.24, 0.22, 0.02]),
  ],
};

export interface Frame { centre: [number, number]; width: number; depth: number; yaw: number }

/** A footprint in the machine's own axes. The drawing's footprint already lies the way the machine stands; its rotation
 *  (clockwise seen from above) says where the front points. `yaw` is that rotation about y for three.js. */
export function frameOf(ring: ReadonlyArray<[number, number]>, rotationDeg: number): Frame {
  const a = (rotationDeg * Math.PI) / 180, cos = Math.cos(a), sin = Math.sin(a);
  const us = ring.map(([x, z]) => x * cos + z * sin), vs = ring.map(([x, z]) => z * cos - x * sin);
  const width = Math.max(...us) - Math.min(...us), depth = Math.max(...vs) - Math.min(...vs);
  const u = Math.min(...us) + width / 2, v = Math.min(...vs) + depth / 2;
  return { centre: [u * cos - v * sin, u * sin + v * cos], width, depth, yaw: -a || 0 };
}

const ROUND: ReadonlySet<Shape> = new Set(["tank"]);
const LONG: ReadonlySet<Shape> = new Set(["conveyor", "oven"]);

/** How a shape lies in a machine's frame: a tank stays round; a conveyor or tunnel runs along the longer side. */
export function placeShape(shape: Shape, { width, depth, yaw }: Frame): { width: number; depth: number; yaw: number } {
  if (ROUND.has(shape)) return { width: Math.min(width, depth), depth: Math.min(width, depth), yaw };
  if (LONG.has(shape) && depth > width) return { width: depth, depth: width, yaw: yaw + Math.PI / 2 };
  return { width, depth, yaw };
}
