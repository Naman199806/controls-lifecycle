/**
 * Brief 351: the way a belt takes between two machines. Straight when it can, else with square corners around the
 * machines and walls, through any corners a person kept. Pure; millimetres; boxes are upright.
 */
import type { Box } from "./guides";
import type { Point } from "./types";

/** Space between a belt's side and a machine it passes. */
const CLEAR = 150;
/** What one more corner is worth, in millimetres of belt. */
const TURN = 1500;
/** How far past the two ends the first search looks, before it looks at the whole floor. */
const NEAR = 8000;

export interface RouteOptions {
  obstacles: readonly Box[];
  floor: { w: number; d: number };
  width: number;
  /** Corners a person dragged, in order. */
  corners?: readonly Point[];
  /** Product comes back along this pair: leave and arrive by the other sides, so the two belts do not lie on each other. */
  loop?: boolean;
}

/* 0 right, 1 down, 2 left, 3 up; -1 any. */
const DIRS: Point[] = [[1, 0], [0, 1], [-1, 0], [0, -1]];
interface Terminal { port: Point; stub: Point; dir: number }

const clamp = (v: number, lo: number, hi: number) => Math.min(Math.max(v, lo), Math.max(lo, hi));
const centreOf = (b: Box): Point => [b.x + b.w / 2, b.y + b.d / 2];

/** Whether the upright segment from a to b enters the box grown by `by`. */
export function crosses(a: Point, b: Point, o: Box, by: number): boolean {
  return Math.max(a[0], b[0]) > o.x - by + 0.5 && Math.min(a[0], b[0]) < o.x + o.w + by - 0.5
    && Math.max(a[1], b[1]) > o.y - by + 0.5 && Math.min(a[1], b[1]) < o.y + o.d + by - 0.5;
}

/** Points on one line, and repeats, removed. */
export function tidyPath(path: readonly Point[]): Point[] {
  const out: Point[] = [];
  for (const p of path) {
    const last = out[out.length - 1];
    if (last && Math.hypot(p[0] - last[0], p[1] - last[1]) < 1) continue;
    const before = out[out.length - 2];
    if (before && Math.abs((last[0] - before[0]) * (p[1] - last[1]) - (last[1] - before[1]) * (p[0] - last[0])) < 1
      && (last[0] - before[0]) * (p[0] - last[0]) + (last[1] - before[1]) * (p[1] - last[1]) > 0) out.pop();
    out.push(p);
  }
  return out;
}

/** One straight run between facing sides, when they share enough of their height or breadth and nothing is in the way. */
function straight(a: Box, b: Box, o: RouteOptions): Point[] | null {
  for (const [along, across, size, breadth] of [["x", "y", "w", "d"], ["y", "x", "d", "w"]] as const) {
    const lo = Math.max(a[across], b[across]), hi = Math.min(a[across] + a[breadth], b[across] + b[breadth]);
    if (hi - lo < Math.min(o.width, a[breadth], b[breadth])) continue;
    const ahead = b[along] >= a[along] + a[size];
    if (!ahead && a[along] < b[along] + b[size]) continue;
    const from = ahead ? a[along] + a[size] : a[along], to = ahead ? b[along] : b[along] + b[size];
    const level = (lo + hi) / 2;
    const at = (v: number): Point => (along === "x" ? [v, level] : [level, v]);
    const path: Point[] = [at(from), at(to)];
    if (Math.abs(to - from) >= 1 && !o.obstacles.some((x) => crosses(path[0], path[1], x, o.width / 2))) return path;
  }
  return null;
}

function sides(box: Box, margin: number, use: readonly number[]): Terminal[] {
  const [cx, cy] = centreOf(box);
  return use.map((dir) => {
    const port: Point = [cx + (DIRS[dir][0] * box.w) / 2, cy + (DIRS[dir][1] * box.d) / 2];
    return { port, stub: [port[0] + DIRS[dir][0] * margin, port[1] + DIRS[dir][1] * margin], dir };
  });
}

/** Grid lines: every one that must be there, then the others that are not within `gap` of one already taken. */
function lines(must: readonly number[], may: readonly number[], lo: number, hi: number, gap: number): number[] {
  const out = [...new Set(must.map((v) => clamp(v, lo, hi)))];
  for (const v of may) {
    const c = clamp(v, lo, hi);
    if (!out.some((u) => Math.abs(u - c) < gap)) out.push(c);
  }
  return out.sort((a, b) => a - b);
}

interface Found { path: Point[]; dir: number; from: Terminal; to: Terminal }

/** A* over the grid of those lines: length plus a price for each corner, never doubling back. */
function search(starts: Terminal[], ends: Terminal[], obstacles: readonly Box[], o: RouteOptions, heading: number): Found | null {
  const half = o.width / 2, margin = half + CLEAR;
  const all = [...starts, ...ends];
  const [sx, sy] = [starts[0].stub, ends[0].stub];
  const xs = lines(all.map((t) => t.stub[0]), [(sx[0] + sy[0]) / 2, ...obstacles.flatMap((b) => [b.x - margin, b.x + b.w + margin])], half, o.floor.w - half, o.width);
  const ys = lines(all.map((t) => t.stub[1]), [(sx[1] + sy[1]) / 2, ...obstacles.flatMap((b) => [b.y - margin, b.y + b.d + margin])], half, o.floor.d - half, o.width);
  const nx = xs.length, ny = ys.length;
  const node = (p: Point): [number, number] => [xs.indexOf(clamp(p[0], half, o.floor.w - half)), ys.indexOf(clamp(p[1], half, o.floor.d - half))];
  const goal = new Map<number, Terminal>();
  for (const t of ends) { const [i, j] = node(t.stub); goal.set(j * nx + i, t); }
  const guess = (x: number, y: number) => ends.reduce((best, t) => Math.min(best, Math.abs(t.stub[0] - x) + Math.abs(t.stub[1] - y)), Infinity);
  // Which steps are blocked, asked once each: 0 unknown, 1 clear, 2 blocked. Two per node: rightwards and downwards.
  const seen = new Uint8Array(nx * ny * 2);
  const blocked = (i: number, j: number, i2: number, j2: number) => {
    const key = (Math.min(j, j2) * nx + Math.min(i, i2)) * 2 + (i === i2 ? 1 : 0);
    if (!seen[key]) {
      const a: Point = [xs[i], ys[j]], b: Point = [xs[i2], ys[j2]];
      seen[key] = obstacles.some((x) => crosses(a, b, x, half)) ? 2 : 1;
    }
    return seen[key] === 2;
  };

  const cost = new Float64Array(nx * ny * 4).fill(Infinity), back = new Int32Array(nx * ny * 4).fill(-1);
  const from = new Map<number, Terminal>();
  const heap: [number, number, number][] = [];   // estimate, cost, state (-1 - state: arrived)
  const push = (e: [number, number, number]) => {
    let n = heap.push(e) - 1;
    while (n && heap[(n - 1) >> 1][0] > e[0]) { heap[n] = heap[(n - 1) >> 1]; n = (n - 1) >> 1; }
    heap[n] = e;
  };
  const pop = () => {
    const top = heap[0], last = heap.pop()!;
    if (heap.length) {
      let n = 0;
      for (;;) {
        let k = n * 2 + 1;
        if (k >= heap.length) break;
        if (k + 1 < heap.length && heap[k + 1][0] < heap[k][0]) k++;
        if (heap[k][0] >= last[0]) break;
        heap[n] = heap[k];
        n = k;
      }
      heap[n] = last;
    }
    return top;
  };
  const open = (i: number, j: number, dir: number, c: number, prev: number, t?: Terminal) => {
    const s = (j * nx + i) * 4 + dir;
    if (c >= cost[s]) return;
    cost[s] = c;
    back[s] = prev;
    if (t) from.set(s, t);
    push([c + guess(xs[i], ys[j]), c, s]);
  };
  for (const t of starts) {
    const [i, j] = node(t.stub);
    for (let dir = 0; dir < 4; dir++) {
      if (t.dir >= 0 ? dir !== t.dir : heading >= 0 && dir === (heading + 2) % 4) continue;
      open(i, j, dir, t.dir < 0 && heading >= 0 && dir !== heading ? TURN : 0, -1, t);
    }
  }
  while (heap.length) {
    const [, c, s] = pop();
    if (s < 0) {
      const last = -1 - s, path: Point[] = [];
      let at = last, first = last;
      while (at >= 0) { const n = at >> 2; path.push([xs[n % nx], ys[Math.floor(n / nx)]]); first = at; at = back[at]; }
      path.reverse();
      const a = from.get(first)!, b = goal.get(last >> 2)!;
      return { path: [a.port, ...path, b.port], dir: b.dir >= 0 ? (b.dir + 2) % 4 : last & 3, from: a, to: b };
    }
    if (c > cost[s]) continue;
    const n = s >> 2, dir = s & 3, i = n % nx, j = Math.floor(n / nx);
    const end = goal.get(n);
    if (end) {
      const arrive = end.dir >= 0 && dir !== (end.dir + 2) % 4;
      if (!(arrive && dir === end.dir)) push([c + (arrive ? TURN : 0), c + (arrive ? TURN : 0), -1 - s]);
    }
    for (let next = 0; next < 4; next++) {
      if (next === (dir + 2) % 4) continue;
      const i2 = i + DIRS[next][0], j2 = j + DIRS[next][1];
      if (i2 < 0 || j2 < 0 || i2 >= nx || j2 >= ny || blocked(i, j, i2, j2)) continue;
      open(i2, j2, next, c + Math.abs(xs[i2] - xs[i]) + Math.abs(ys[j2] - ys[j]) + (next === dir ? 0 : TURN), s);
    }
  }
  return null;
}

/** A jog shorter than the belt is wide is taken out by sliding the run after it (and its port) along the machine's side. */
function unjog(path: Point[], a: Box | null, b: Box | null, width: number): Point[] {
  let out = tidyPath(path);
  const onSide = (p: Point, box: Box | null) => !!box && p[0] >= box.x - 1 && p[0] <= box.x + box.w + 1 && p[1] >= box.y - 1 && p[1] <= box.y + box.d + 1;
  for (let i = 1; i < out.length - 2; i++) {
    const [p, q] = [out[i], out[i + 1]];
    if (Math.hypot(q[0] - p[0], q[1] - p[1]) >= width) continue;
    const slide = (ns: number[], dx: number, dy: number) => out.map((v, n): Point => (ns.includes(n) ? [v[0] + dx, v[1] + dy] : v));
    // The run after the jog moves back, else the run before it moves forward.
    const after = slide([i + 1, i + 2], p[0] - q[0], p[1] - q[1]), before = slide([i - 1, i], q[0] - p[0], q[1] - p[1]);
    if (i + 2 < out.length - 1 || onSide(after[i + 2], b)) out = tidyPath(after);
    else if (i - 1 > 0 || onSide(before[i - 1], a)) out = tidyPath(before);
    else continue;
    i = 0;
  }
  return out;
}

export function routeBelt(a: Box, b: Box, o: RouteOptions): Point[] {
  const corners = o.corners ?? [];
  if (!corners.length && !o.loop) {
    const run = straight(a, b, o);
    if (run) return run.map(round);
  }
  const half = o.width / 2, margin = half + CLEAR;
  const [ca, cb] = [centreOf(a), centreOf(b)];
  const use = !o.loop || corners.length ? [0, 1, 2, 3] : Math.abs(cb[0] - ca[0]) >= Math.abs(cb[1] - ca[1]) ? [1, 3] : [0, 2];
  const clear = (t: Terminal) => !o.obstacles.some((x) => crosses(t.port, t.stub, x, 0));
  const inside = (t: Terminal) => t.stub[0] >= half - 1 && t.stub[0] <= o.floor.w - half + 1 && t.stub[1] >= half - 1 && t.stub[1] <= o.floor.d - half + 1;
  const ports = (box: Box) => {
    const every = sides(box, margin, use);
    const open = every.filter((t) => inside(t) && clear(t));
    return open.length ? open : every;
  };
  const via = corners.map((c): Terminal[] => [{ port: c, stub: c, dir: -1 }]);
  const stops = [ports(a), ...via, ports(b)];

  const span = (near: number) => {
    const x0 = Math.min(a.x, b.x, ...corners.map((c) => c[0])) - near, x1 = Math.max(a.x + a.w, b.x + b.w, ...corners.map((c) => c[0])) + near;
    const y0 = Math.min(a.y, b.y, ...corners.map((c) => c[1])) - near, y1 = Math.max(a.y + a.d, b.y + b.d, ...corners.map((c) => c[1])) + near;
    return o.obstacles.filter((x) => x.x < x1 && x.x + x.w > x0 && x.y < y1 && x.y + x.d > y0);
  };
  const legs = (obstacles: readonly Box[]) => {
    let path: Point[] = [], heading = -1;
    for (let n = 0; n + 1 < stops.length; n++) {
      // Its own two machines are in the way too: a belt leaves by a side and does not run back through.
      const found = search(stops[n], stops[n + 1], [...obstacles, a, b], o, heading);
      if (!found) return null;
      path = [...path, ...found.path];
      heading = found.dir;
    }
    return path;
  };
  const path = legs(span(NEAR)) ?? legs(o.obstacles) ?? [ca, ...corners, cb].flatMap((p, n, all): Point[] => (n ? [[p[0], all[n - 1][1]], p] : [p]));
  const lo = (p: Point): Point => [clamp(p[0], half, o.floor.w - half), clamp(p[1], half, o.floor.d - half)];
  return unjog(path.map(lo), corners.length ? null : a, corners.length ? null : b, o.width).map(round);
}

const round = (p: Point): Point => [Math.round(p[0]), Math.round(p[1])];
