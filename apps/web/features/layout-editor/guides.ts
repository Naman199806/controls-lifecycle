/**
 * Brief 350: while something is dragged, its edges and middle snap to its neighbours' (guides win over the grid), the
 * distance to the nearest one on each side is measured, and nothing leaves the floor. Pure, on upright boxes.
 */
import { snap } from "./logic";
import type { Point } from "./types";

export interface Box { x: number; y: number; w: number; d: number }
export interface GuideLine { axis: "x" | "y"; at: number; from: number; to: number }
export interface Gap { side: "left" | "right" | "above" | "below"; mm: number; from: Point; to: Point; other: number }
export interface Dragged { dx: number; dy: number; lines: GuideLine[]; gaps: Gap[] }

export interface DragOptions {
  grid: number;
  /** How near an edge or middle must be to snap, mm. */
  within: number;
  guides: boolean;
  floor: { w: number; d: number };
}

type Axis = "x" | "y";
const along = { x: "w", y: "d" } as const;
const edges = (b: Box, a: Axis) => [b[a], b[a] + b[along[a]]];
const middle = (b: Box, a: Axis) => b[a] + b[along[a]] / 2;

/** The smallest step that puts an edge on a neighbour's edge, or the middle on a neighbour's middle. */
function nearest(moving: Box, others: readonly Box[], axis: Axis, within: number): number | null {
  let best: number | null = null;
  const take = (step: number) => { if (Math.abs(step) <= within && (best === null || Math.abs(step) < Math.abs(best))) best = step; };
  const [a, b] = edges(moving, axis), m = middle(moving, axis);
  for (const o of others) {
    const [c, e] = edges(o, axis);
    take(c - a); take(e - a); take(c - b); take(e - b); take(middle(o, axis) - m);
  }
  return best;
}

/** The guide lines of a box where it now is: one per value it shares, long enough to reach everything that shares it. */
function linesAt(moving: Box, others: readonly Box[], axis: Axis): GuideLine[] {
  const cross: Axis = axis === "x" ? "y" : "x";
  const out = new Map<number, GuideLine>();
  const add = (at: number, o: Box) => {
    const key = Math.round(at);
    const line = out.get(key) ?? { axis, at, from: moving[cross], to: moving[cross] + moving[along[cross]] };
    out.set(key, { ...line, from: Math.min(line.from, o[cross]), to: Math.max(line.to, o[cross] + o[along[cross]]) });
  };
  for (const o of others) {
    for (const v of edges(moving, axis)) if (edges(o, axis).some((u) => Math.abs(u - v) < 0.5)) add(v, o);
    if (Math.abs(middle(o, axis) - middle(moving, axis)) < 0.5) add(middle(moving, axis), o);
  }
  return [...out.values()];
}

/** The nearest neighbour on each side: one that stands level with the box, and how far away. */
export function gapsAround(box: Box, others: readonly Box[]): Gap[] {
  const out: Gap[] = [];
  for (const [side, axis, ahead] of [["left", "x", false], ["right", "x", true], ["above", "y", false], ["below", "y", true]] as const) {
    const cross: Axis = axis === "x" ? "y" : "x";
    let found: Gap | null = null;
    others.forEach((o, other) => {
      const lo = Math.max(o[cross], box[cross]), hi = Math.min(o[cross] + o[along[cross]], box[cross] + box[along[cross]]);
      const mm = ahead ? o[axis] - (box[axis] + box[along[axis]]) : box[axis] - (o[axis] + o[along[axis]]);
      if (hi <= lo || mm <= 0.5 || (found && found.mm <= mm)) return;
      const level = (lo + hi) / 2, start = ahead ? box[axis] + box[along[axis]] : o[axis] + o[along[axis]];
      const at = (v: number): Point => (axis === "x" ? [v, level] : [level, v]);
      found = { side, mm: Math.round(mm), from: at(start), to: at(start + mm), other };
    });
    if (found) out.push(found);
  }
  return out;
}

/** Where a box starting at `start` and dragged by (dx, dy) ends up, and what to draw about it. */
export function dragTo(start: Box, others: readonly Box[], dx: number, dy: number, o: DragOptions): Dragged {
  const moved = { ...start, x: start.x + dx, y: start.y + dy };
  const place = (axis: Axis) => {
    const step = o.guides ? nearest(moved, others, axis, o.within) : null;
    const want = step === null ? snap(moved[axis], o.grid) : moved[axis] + step;
    const max = o.floor[along[axis]] - start[along[axis]];
    const got = Math.min(Math.max(want, 0), Math.max(0, max));
    return Math.round(got * 1000) / 1000;
  };
  const at = { ...start, x: place("x"), y: place("y") };
  return {
    dx: Math.round((at.x - start.x) * 1000) / 1000, dy: Math.round((at.y - start.y) * 1000) / 1000,
    lines: o.guides ? [...linesAt(at, others, "x"), ...linesAt(at, others, "y")] : [],
    gaps: o.guides ? gapsAround(at, others) : [],
  };
}

/** What a box lines up with, in words: at most one for across and one for down. */
export function lineUps(box: Box, others: readonly (Box & { name: string })[]): string[] {
  const out: string[] = [];
  for (const [axis, words] of [["x", ["Left edge", "Centre", "Right edge"]], ["y", ["Top edge", "Middle", "Bottom edge"]]] as const) {
    const values = (b: Box) => [b[axis], middle(b, axis), b[axis] + b[along[axis]]];
    const mine = values(box);
    for (const [n, word] of words.entries()) {
      const other = others.find((o) => Math.abs(values(o)[n] - mine[n]) < 0.5);
      if (other) { out.push(`${word} lines up with ${other.name}`); break; }
    }
  }
  return out;
}
