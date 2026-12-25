/** Pure view and drawing maths for the line map. Layout units are millimetres, origin top-left, x right, y down
 *  (brief 308's drawing convention); the screen is px. */
import type { LiveMachine } from "../live/types";
import type { Layout, LayoutItem, LayoutLink } from "./types";

export type Point = [number, number];
export interface View { scale: number; tx: number; ty: number }
export interface Size { width: number; height: number }
export interface Box { x: number; y: number; w: number; h: number }

export const PAD_PX = 16;
const MIN_ZOOM = 0.5;
const MAX_ZOOM = 30;

/** The whole drawing, centred. */
export function fitView(layout: { width_mm: number; depth_mm: number }, size: Size, pad = PAD_PX): View {
  const scale = Math.max(1e-6, Math.min((size.width - 2 * pad) / layout.width_mm, (size.height - 2 * pad) / layout.depth_mm));
  return { scale, tx: (size.width - layout.width_mm * scale) / 2, ty: (size.height - layout.depth_mm * scale) / 2 };
}

/** The view that frames these points (an area or one machine), with a margin, never closer than fit allows. */
export function frameView(points: ReadonlyArray<Point>, fit: View, size: Size, pad = 56): View {
  const b = bounds(points);
  const scale = Math.min(fit.scale * MAX_ZOOM, Math.max(fit.scale,
    Math.min((size.width - 2 * pad) / Math.max(1, b.w), (size.height - 2 * pad) / Math.max(1, b.h))));
  return { scale, tx: size.width / 2 - (b.x + b.w / 2) * scale, ty: size.height / 2 - (b.y + b.h / 2) * scale };
}

/** Slow in, slow out: how far a flight has got at time share `t` (0..1). */
export const ease = (t: number) => (t >= 1 ? 1 : t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

export const between = (a: View, b: View, k: number): View => ({
  scale: a.scale + (b.scale - a.scale) * k, tx: a.tx + (b.tx - a.tx) * k, ty: a.ty + (b.ty - a.ty) * k,
});

/** Zoom by `factor` keeping the screen point (px, py) still; limited around the fitted scale. */
export function zoomAt(view: View, fit: View, factor: number, px: number, py: number): View {
  const scale = Math.min(fit.scale * MAX_ZOOM, Math.max(fit.scale * MIN_ZOOM, view.scale * factor));
  const k = scale / view.scale;
  return { scale, tx: px - (px - view.tx) * k, ty: py - (py - view.ty) * k };
}

export const panBy = (view: View, dx: number, dy: number): View => ({ ...view, tx: view.tx + dx, ty: view.ty + dy });

export const toScreen = (view: View, [x, y]: Point): Point => [view.tx + x * view.scale, view.ty + y * view.scale];

export function bounds(points: ReadonlyArray<Point>): Box {
  const xs = points.map((p) => p[0]), ys = points.map((p) => p[1]);
  const x = Math.min(...xs), y = Math.min(...ys);
  return { x, y, w: Math.max(...xs) - x, h: Math.max(...ys) - y };
}

/** An item's box on screen, grown around its centre to at least `min` px so it stays tappable. */
export function screenBox(view: View, footprint: ReadonlyArray<Point>, min = 0): Box {
  const b = bounds(footprint);
  const [x, y] = toScreen(view, [b.x, b.y]);
  const w = Math.max(min, b.w * view.scale), h = Math.max(min, b.h * view.scale);
  return { x: x - (w - b.w * view.scale) / 2, y: y - (h - b.h * view.scale) / 2, w, h };
}

/** The pan that brings a box fully into view (used when keyboard focus lands on an off-screen machine). */
export function reveal(view: View, box: Box, size: Size, pad = PAD_PX): View {
  const shift = (start: number, len: number, max: number) =>
    start < pad ? pad - start : start + len > max - pad ? Math.max(max - pad - start - len, pad - start) : 0;
  const dx = shift(box.x, box.w, size.width), dy = shift(box.y, box.h, size.height);
  return dx || dy ? panBy(view, dx, dy) : view;
}

const NICE_M = [0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000];

/** The longest round length that fits in `maxPx`. */
export function scaleBar(scale: number, maxPx = 140): { metres: number; px: number; label: string } {
  const metres = [...NICE_M].reverse().find((m) => m * 1000 * scale <= maxPx) ?? NICE_M[0];
  return { metres, px: metres * 1000 * scale, label: `${metres} m` };
}

export const points = (path: ReadonlyArray<Point>) => path.map((p) => p.join(",")).join(" ");

function centre(item: LayoutItem): Point {
  const b = bounds(item.footprint);
  return [b.x + b.w / 2, b.y + b.h / 2];
}

/** A link's drawn path: its own polyline, else centre to centre. Null when an end is missing. */
export function linkPath(link: LayoutLink, items: ReadonlyMap<string, LayoutItem>): Point[] | null {
  if (link.path.length >= 2) return link.path;
  const a = items.get(link.from_item), b = items.get(link.to_item);
  return a && b ? [centre(a), centre(b)] : null;
}

/** The point a given share (0..1) of the way along a path, and the direction there in degrees. */
export function along(path: ReadonlyArray<Point>, share: number): { at: Point; deg: number; done: Point[] } {
  const lengths = path.slice(1).map((p, i) => Math.hypot(p[0] - path[i][0], p[1] - path[i][1]));
  let left = Math.min(1, Math.max(0, share)) * lengths.reduce((a, b) => a + b, 0);
  const done: Point[] = [path[0]];
  for (let i = 0; i < lengths.length; i++) {
    const [a, b] = [path[i], path[i + 1]];
    if (left <= lengths[i] || i === lengths.length - 1) {
      const t = lengths[i] ? Math.min(1, left / lengths[i]) : 0;
      const at: Point = [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
      return { at, deg: (Math.atan2(b[1] - a[1], b[0] - a[0]) * 180) / Math.PI, done: [...done, at] };
    }
    left -= lengths[i];
    done.push(b);
  }
  return { at: path[0], deg: 0, done };
}

export interface Buffer { share: number | null; text: string }

const BUFFER_NAME = /buffer|accumulat/i;

/** Fill of the buffer on a link, only from a watched "buffer" or "accumulation" level on either end: never guessed. */
export function bufferFill(capacity: number | null, from: LiveMachine | undefined, to: LiveMachine | undefined): Buffer | null {
  const holds = capacity == null ? null : `holds ${capacity}`;
  const p = [from, to].flatMap((m) => (m && !m.stale ? m.parameters : [])).find((x) => BUFFER_NAME.test(x.name) && x.last_value != null);
  if (p) {
    const v = p.last_value!;
    if (p.unit === "%") return { share: Math.min(1, Math.max(0, v / 100)), text: `Buffer ${Math.round(v)}%` };
    if (capacity) return { share: Math.min(1, Math.max(0, v / capacity)), text: `Buffer ${Math.round(v)} of ${capacity}` };
  }
  return holds ? { share: null, text: `Buffer ${holds}, no level data` } : null;
}

/** Machine items in product-flow order (left to right, then top to bottom), which is also the keyboard order. */
export function machineItems(layout: Pick<Layout, "items">): LayoutItem[] {
  const key = (i: LayoutItem) => { const b = bounds(i.footprint); return [b.x, b.y] as const; };
  return layout.items.filter((i) => i.kind === "machine" && i.machine_id)
    .sort((a, b) => key(a)[0] - key(b)[0] || key(a)[1] - key(b)[1]);
}
