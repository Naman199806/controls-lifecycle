/**
 * Brief 349: what part of the floor is on screen, and the gestures that change it. The drawing is an SVG whose viewBox is
 * the `View`, centred in its box (the SVG default), so screen and millimetre positions convert with the box's size alone.
 * Pure; screen positions are relative to the drawing's top-left corner.
 */
import type { Drawing, Point } from "./types";

export interface View { x: number; y: number; w: number; h: number }
export interface Size { w: number; h: number }
export interface ScreenBox { left: number; top: number; right: number; bottom: number }

const MIN_W = 1000, MAX_W = 40_000_000;

export const fitView = (d: Drawing): View => {
  const pad = Math.max(d.width_mm, d.depth_mm) * 0.03;
  return { x: -pad, y: -pad, w: d.width_mm + pad * 2, h: d.depth_mm + pad * 2 };
};

export const mmPerPx = (v: View, s: Size): number => Math.max(v.w / (s.w || 1), v.h / (s.h || 1));

const offset = (v: View, s: Size, k: number): Point => [(s.w - v.w / k) / 2, (s.h - v.h / k) / 2];

export function toMm(v: View, s: Size, p: Point): Point {
  const k = mmPerPx(v, s), o = offset(v, s, k);
  return [v.x + (p[0] - o[0]) * k, v.y + (p[1] - o[1]) * k];
}

export function toPx(v: View, s: Size, p: Point): Point {
  const k = mmPerPx(v, s), o = offset(v, s, k);
  return [(p[0] - v.x) / k + o[0], (p[1] - v.y) / k + o[1]];
}

/** Zoom by `k` (below 1 is closer), holding the floor point `at` where it is on screen. */
export function zoomAt(v: View, at: Point, k: number): View {
  const f = Math.min(Math.max(v.w * k, MIN_W), MAX_W) / v.w;
  return { x: at[0] - (at[0] - v.x) * f, y: at[1] - (at[1] - v.y) * f, w: v.w * f, h: v.h * f };
}

export const wheelAction = (e: { ctrlKey: boolean; metaKey: boolean }, inUse: boolean): "scroll" | "zoom" | "pan" =>
  e.ctrlKey || e.metaKey ? "zoom" : inUse ? "pan" : "scroll";

/** Two fingers that started at `from` and are now at `to`: the floor point between them stays between them. */
export function pinchView(start: View, size: Size, from: [Point, Point], to: [Point, Point]): View {
  const mid = (p: [Point, Point]): Point => [(p[0][0] + p[1][0]) / 2, (p[0][1] + p[1][1]) / 2];
  const apart = (p: [Point, Point]) => Math.hypot(p[1][0] - p[0][0], p[1][1] - p[0][1]) || 1;
  const under = toMm(start, size, mid(from));
  const zoomed = zoomAt(start, under, apart(from) / apart(to));
  const now = toMm(zoomed, size, mid(to));
  return { ...zoomed, x: zoomed.x + under[0] - now[0], y: zoomed.y + under[1] - now[1] };
}

/** Where the bar for the picked thing goes: centred above it, else below, else at the top; always inside the drawing. */
export function placeBar(picked: ScreenBox, bar: Size, area: Size): { left: number; top: number } {
  const gap = 8, edge = 4;
  const above = picked.top - bar.h - gap, below = picked.bottom + gap;
  const top = above >= edge ? above : below + bar.h <= area.h - edge ? below : edge;
  const left = Math.max(edge, Math.min(area.w - bar.w - edge, (picked.left + picked.right) / 2 - bar.w / 2));
  return { left: Math.round(left), top: Math.round(top) };
}

const lastNumber = (name: string) => /(\d+)\D*$/.exec(name)?.[1] ?? "";

/**
 * A name in `chars` characters. One that does not fit becomes its last number, when `byNumber` (no other machine has
 * that number); else its middle goes, so "Filler A" and "Filler B" never read the same.
 */
export function shortName(name: string, chars: number, byNumber = true): string {
  if (name.length <= chars) return name;
  const number = byNumber ? lastNumber(name) : "";
  if (number && number.length <= chars) return number;
  if (chars < 6) return "";
  const head = Math.ceil((chars - 1) / 2);
  return `${name.slice(0, head).trimEnd()}…${name.slice(head + 1 - chars).trimStart()}`;
}

/** How wide each name may be, in the same unit as the boxes: up to the middle of the nearest name on the same height, so two names never meet. */
export function nameRooms(boxes: { id: string; x: number; y: number; w: number; h: number }[], line: number): Map<string, number> {
  const mid = (b: { x: number; w: number }) => b.x + b.w / 2;
  return new Map(boxes.map((a) => [a.id, Math.min(Infinity, ...boxes
    .filter((b) => b.id !== a.id && Math.abs(b.y + b.h - a.y - a.h) < line)
    .map((b) => Math.abs(mid(b) - mid(a))))]));
}

/**
 * Each machine's name as far as it fits. Where not even a number fits side by side, the numbers go in turn under and
 * over their boxes, which gives each twice the room.
 */
export function machineNames(
  machines: { id: string; name: string; x: number; y: number; w: number; h: number }[], char: number, line: number,
): Map<string, { text: string; over: boolean }> {
  const rooms = nameRooms(machines, line);
  const numbers = machines.map((m) => lastNumber(m.name));
  const alone = (name: string) => numbers.filter((n) => n === lastNumber(name)).length === 1;
  const out = new Map(machines.map((m) => [m.id, { text: shortName(m.name, Math.floor((rooms.get(m.id) ?? m.w) / char) - 1, alone(m.name)), over: false }]));
  if ([...out.values()].every((n) => n.text)) return out;
  const across = machines.slice().sort((a, b) => a.x - b.x);
  for (const [half, over] of [[0, false], [1, true]] as const) {
    const turn = across.filter((_, n) => n % 2 === half);
    const room = nameRooms(turn, line);
    for (const m of turn) {
      if (out.get(m.id)!.text) continue;
      const number = alone(m.name) ? lastNumber(m.name) : "";
      if (number && number.length * char <= (room.get(m.id) ?? m.w)) out.set(m.id, { text: number, over });
    }
  }
  return out;
}
