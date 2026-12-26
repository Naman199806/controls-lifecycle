/** Brief 353: printing at a true scale. Paper sizes are the drawing's room in millimetres, inside the margins and title. */
import type { Unit } from "./units";

export interface Paper { name: string; css: string; w: number; h: number }
export const PAPERS = {
  a4: { name: "A4 landscape", css: "A4 landscape", w: 277, h: 155 },
  a3: { name: "A3 landscape", css: "A3 landscape", w: 400, h: 240 },
  letter: { name: "Letter landscape", css: "letter landscape", w: 259, h: 160 },
} satisfies Record<string, Paper>;
export type PaperKey = keyof typeof PAPERS;

const SCALES = [20, 25, 50, 75, 100, 150, 200, 250, 300, 500, 750, 1000, 1500, 2000, 2500, 5000, 7500, 10_000, 20_000, 50_000, 100_000];

/** The N of 1:N: the smallest round number at which the floor fits the paper. */
export const scaleFor = (width_mm: number, depth_mm: number, paper: Paper): number =>
  SCALES.find((n) => width_mm / n <= paper.w && depth_mm / n <= paper.h) ?? Math.ceil(Math.max(width_mm / paper.w, depth_mm / paper.h));

const FOOT = 304.8;
const STEPS = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000];

export function scaleBar(scale: number, unit: Unit): { floor_mm: number; paper_mm: number; label: string } {
  const one = unit === "m" ? 1000 : FOOT;
  const n = [...STEPS].reverse().find((s) => (s * one) / scale <= 60) ?? STEPS[0];
  return { floor_mm: n * one, paper_mm: Math.round(((n * one) / scale) * 100) / 100, label: unit === "m" ? `${n} m` : `${n}′` };
}
