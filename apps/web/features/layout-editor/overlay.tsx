"use client";
/**
 * What is drawn over the floor while picking and dragging (brief 350): the handles of one item, the box around several,
 * the box being dragged, the guides with their distances, and the size while sizing. Brief 351: the dots a belt is pulled
 * from, and the corners of a picked belt.
 */
import type { PointerEvent as ReactPointerEvent } from "react";
import { handlePoints, type Side } from "./arrange";
import type { Gap, GuideLine } from "./guides";
import { bounds, frame, itemSize } from "./logic";
import type { Item, Point } from "./types";
import { formatLength, type Unit } from "./units";

/* Screen pixels. A finger needs 44 px, and the handles stand off the item so the finger does not hide its corner. */
const HIT_R = 22, DOT_R = 8, ROTATE_OFF = 64, RESIZE_OFF = 20;
/** A side shorter than this on screen has no handle of its own between its corners: they would sit on each other. */
const SIDE_MIN = 48;
/** Past the sizing handles, so both can be pressed. */
const PULL_OFF = 52;

/** Where the dots stand: off the right, left and bottom sides (the top has the turning handle). */
export function pullPlaces(it: Item, px: number): Point[] {
  const b = bounds(it.footprint), out = PULL_OFF * px;
  return [[b.x + b.w + out, b.y + b.d / 2], [b.x - out, b.y + b.d / 2], [b.x + b.w / 2, b.y + b.d + out]];
}

export function BeltDots({ item, px, onPull }: { item: Item; px: number; onPull: (e: ReactPointerEvent, from: Point) => void }) {
  return (
    <g>
      {pullPlaces(item, px).map((at, n) => (
        <g key={n} data-handle="belt" className="cursor-crosshair" onPointerDown={(e) => { if (e.button === 0) onPull(e, at); }}>
          <title>Pull to the next machine to add a belt</title>
          <circle cx={at[0]} cy={at[1]} r={HIT_R * px} fill="transparent" />
          <circle cx={at[0]} cy={at[1]} r={(DOT_R + 2) * px} className="fill-accent stroke-surface" strokeWidth={2} vectorEffect="non-scaling-stroke" />
          <path d={`M ${at[0] - 5 * px} ${at[1]} h ${10 * px} M ${at[0]} ${at[1] - 5 * px} v ${10 * px}`} className="stroke-accent-ink" strokeWidth={2} vectorEffect="non-scaling-stroke" />
        </g>
      ))}
    </g>
  );
}

export function CornerDots({ at, px, onDrag }: { at: Point[]; px: number; onDrag: (e: ReactPointerEvent, at: Point) => void }) {
  return (
    <g>
      {at.map((q) => (
        <g key={q.join()} data-handle="corner" className="cursor-grab" onPointerDown={(e) => { if (e.button === 0) onDrag(e, q); }}>
          <circle cx={q[0]} cy={q[1]} r={HIT_R * px} fill="transparent" />
          <circle cx={q[0]} cy={q[1]} r={DOT_R * px} className="fill-surface stroke-focus" strokeWidth={2} vectorEffect="non-scaling-stroke" />
        </g>
      ))}
    </g>
  );
}

/** The places the handles stand, for the bar to keep clear of. */
export function handlePlaces(it: Item, px: number): Point[] {
  return [...handlePoints(it, RESIZE_OFF * px).map((h) => h.at), turnHandle(it, px)];
}

function turnHandle(it: Item, px: number): Point {
  const { top } = frame(it), a = (it.rotation_deg * Math.PI) / 180;
  return [top[0] + Math.sin(a) * ROTATE_OFF * px, top[1] - Math.cos(a) * ROTATE_OFF * px];
}

const cursor = ([x, y]: Side) => (x * y === 1 ? "cursor-nwse-resize" : x * y === -1 ? "cursor-nesw-resize" : x ? "cursor-ew-resize" : "cursor-ns-resize");

export function Handles({ item, px, onTurn, onSize }: {
  item: Item; px: number;
  onTurn: (e: ReactPointerEvent) => void;
  /** `edge` is the point of the item's side or corner that the handle sizes. */
  onSize: (e: ReactPointerEvent, side: Side, edge: Point) => void;
}) {
  const { w, d } = itemSize(item);
  const edges = handlePoints(item, 0), off = handlePoints(item, RESIZE_OFF * px);
  const { top } = frame(item), turn = turnHandle(item, px);
  const shown = off.map((h, n) => ({ ...h, edge: edges[n].at }))
    .filter(({ side: [sx, sy] }) => (sx && sy) || (sx ? d / px >= SIDE_MIN : w / px >= SIDE_MIN))
    .sort((a, b) => Math.abs(a.side[0] * a.side[1]) - Math.abs(b.side[0] * b.side[1]));   // corners on top
  return (
    <g>
      <line x1={top[0]} y1={top[1]} x2={turn[0]} y2={turn[1]} className="stroke-focus" vectorEffect="non-scaling-stroke" />
      <g data-handle="rotate" className="cursor-grab" onPointerDown={(e) => { if (e.button === 0) onTurn(e); }}>
        <circle cx={turn[0]} cy={turn[1]} r={HIT_R * px} fill="transparent" />
        <circle cx={turn[0]} cy={turn[1]} r={DOT_R * px} className="fill-surface stroke-focus" strokeWidth={2} vectorEffect="non-scaling-stroke" />
      </g>
      {shown.map((h) => (
        <g key={h.side.join()} data-handle="resize" data-side={h.side.join()} className={cursor(h.side)}
          onPointerDown={(e) => { if (e.button === 0) onSize(e, h.side, h.edge); }}>
          <circle cx={h.at[0]} cy={h.at[1]} r={HIT_R * px} fill="transparent" />
          <rect x={h.at[0] - DOT_R * px} y={h.at[1] - DOT_R * px} width={DOT_R * 2 * px} height={DOT_R * 2 * px}
            className="fill-surface stroke-focus" strokeWidth={2} vectorEffect="non-scaling-stroke" />
        </g>
      ))}
    </g>
  );
}

export function GroupOutline({ items }: { items: Item[] }) {
  const b = bounds(items.flatMap((i) => i.footprint));
  return <rect data-group x={b.x} y={b.y} width={b.w} height={b.d} fill="none" pointerEvents="none" className="stroke-focus" strokeDasharray="6 4" vectorEffect="non-scaling-stroke" />;
}

export function PickBox({ from, to }: { from: Point; to: Point }) {
  return (
    <rect data-pickbox x={Math.min(from[0], to[0])} y={Math.min(from[1], to[1])} width={Math.abs(to[0] - from[0])} height={Math.abs(to[1] - from[1])}
      pointerEvents="none" className="fill-accent-soft stroke-focus" fillOpacity={0.4} vectorEffect="non-scaling-stroke" />
  );
}

function Words({ at, px, text }: { at: Point; px: number; text: string }) {
  return (
    <text x={at[0]} y={at[1]} fontSize={13 * px} textAnchor="middle" dominantBaseline="middle" strokeWidth={4 * px} paintOrder="stroke"
      className="fill-ink stroke-surface font-semibold">{text}</text>
  );
}

export function Guides({ lines, gaps, px, unit }: { lines: GuideLine[]; gaps: Gap[]; px: number; unit: Unit }) {
  return (
    <g pointerEvents="none" aria-hidden="true">
      {lines.map((l) => {
        const reach = 12 * px;
        const [a, b]: Point[] = l.axis === "x" ? [[l.at, l.from - reach], [l.at, l.to + reach]] : [[l.from - reach, l.at], [l.to + reach, l.at]];
        return <line key={`${l.axis}${l.at}`} data-guide={l.axis} x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} className="stroke-focus" strokeDasharray="5 4" vectorEffect="non-scaling-stroke" />;
      })}
      {gaps.map((g) => {
        const across = g.side === "left" || g.side === "right", tick = 6 * px;
        const end = (p: Point, key: string) => <line key={key} x1={p[0] - (across ? 0 : tick)} y1={p[1] - (across ? tick : 0)} x2={p[0] + (across ? 0 : tick)} y2={p[1] + (across ? tick : 0)} className="stroke-focus" vectorEffect="non-scaling-stroke" />;
        return (
          <g key={g.side} data-gap={g.side}>
            <line x1={g.from[0]} y1={g.from[1]} x2={g.to[0]} y2={g.to[1]} className="stroke-focus" vectorEffect="non-scaling-stroke" />
            {end(g.from, "a")}
            {end(g.to, "b")}
            <Words px={px} text={formatLength(g.mm, unit)} at={[(g.from[0] + g.to[0]) / 2 + (across ? 0 : 28 * px), (g.from[1] + g.to[1]) / 2 - (across ? 11 * px : 0)]} />
          </g>
        );
      })}
    </g>
  );
}

export function SizeWords({ item, px, unit }: { item: Item; px: number; unit: Unit }) {
  const { w, d } = itemSize(item), b = bounds(item.footprint);
  return <g data-size pointerEvents="none"><Words px={px} at={[b.x + b.w / 2, b.y - 14 * px]} text={`${formatLength(w, unit)} × ${formatLength(d, unit)}`} /></g>;
}
