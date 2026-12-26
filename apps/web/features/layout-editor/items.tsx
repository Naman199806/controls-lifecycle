"use client";
/**
 * One item and one name of the drawing (brief 350). Memoised, so a drag redraws none of them: the canvas sets the
 * canvas hides the ones marked `data-moved` and draws them in a layer above (./layers).
 */
import { memo, type KeyboardEvent, type PointerEvent as ReactPointerEvent, type RefObject } from "react";
import { bounds } from "./logic";
import { Look } from "./look";
import type { Shape } from "@/features/machine-models/shape";
import type { Item } from "./types";

export const FILL: Record<Item["kind"], string> = {
  machine: "fill-accent-soft stroke-accent-strong", conveyor: "fill-status-mature-soft stroke-status-mature",
  zone: "fill-surface-sunken stroke-line-strong", wall: "fill-ink-muted stroke-ink", label: "fill-surface stroke-line",
};

export interface ItemHandlers {
  down: (e: ReactPointerEvent, it: Item) => void;
  focus: (it: Item) => void;
  key: (e: KeyboardEvent, id: string) => void;
}

export const ItemShape = memo(function ItemShape({ item: it, on, flagged, editable, small, moved, fixed, handlers, shape, px }: {
  item: Item; on: boolean; flagged: boolean; editable: boolean;
  /** Too small on screen for a finger: a wide outline takes the press. */
  small: boolean;
  moved: boolean; handlers: RefObject<ItemHandlers>;
  /** A belt: it follows its machines and is not dragged. */
  fixed: boolean;
  /** The machine's shape from above, and the floor under one screen pixel. */
  shape: Shape | null; px: number;
}) {
  const b = bounds(it.footprint);
  const points = it.footprint.map((q) => q.join(",")).join(" ");
  return (
    <g data-item={it.label || it.kind} data-kind={it.kind} data-x={Math.round(b.x)} data-y={Math.round(b.y)} data-locked={it.locked || undefined}
      data-moved={moved || undefined} tabIndex={editable ? 0 : undefined} role={editable ? "button" : "img"} aria-pressed={editable ? on : undefined}
      aria-label={`${`${it.kind} ${it.label}`.trim()}${it.locked ? ", locked" : ""}`}
      onFocus={() => handlers.current.focus(it)} onKeyDown={(e) => handlers.current.key(e, it.id)} onPointerDown={(e) => handlers.current.down(e, it)}
      className={`focus-visible:outline-none ${editable && !it.locked ? (fixed ? "cursor-pointer" : "cursor-move") : ""}`}>
      {small && <polygon points={points} fill="none" stroke="transparent" strokeWidth={24} vectorEffect="non-scaling-stroke" pointerEvents="stroke" />}
      <polygon points={points} vectorEffect="non-scaling-stroke"
        className={`${FILL[it.kind]} ${flagged ? "stroke-danger" : ""}`} strokeWidth={on ? 3 : flagged ? 2.5 : 1}
        strokeDasharray={it.kind === "zone" ? "6 4" : it.locked ? "3 3" : undefined} />
      <Look item={it} shape={shape} px={px} />
    </g>
  );
});

export const ItemName = memo(function ItemName({ x, y, size, text, moved }: { x: number; y: number; size: number; text: string; moved: boolean }) {
  return (
    <text x={x} y={y} data-moved={moved || undefined} fontSize={size} textAnchor="middle" dominantBaseline="middle" strokeWidth={size / 4} paintOrder="stroke"
      className="fill-ink stroke-surface">{text}</text>
  );
});
