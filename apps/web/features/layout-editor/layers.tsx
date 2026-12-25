"use client";
/**
 * Brief 350: what moves during a drag is drawn in layers of its own over the floor, so the floor under it is painted once
 * and not on every step (260 outlined names cost more than a frame). The picked items ride one layer that is only shifted;
 * the links they pull and the guides are painted on another. Both are pictures only: nothing here takes a press.
 */
import { memo, type ReactNode } from "react";
import { FILL } from "./items";
import { Look } from "./look";
import type { Shape } from "@/features/machine-models/shape";
import type { Item } from "./types";
import type { View } from "./view";

export function Layer({ view, shift, name, children }: { view: View; shift?: [number, number]; name: string; children: ReactNode }) {
  return (
    <svg data-layer={name} viewBox={`${view.x} ${view.y} ${view.w} ${view.h}`} aria-hidden="true"
      className="pointer-events-none absolute left-0 top-0 h-full w-full overflow-visible"
      style={{ willChange: "transform", transform: shift ? `translate(${shift[0]}px, ${shift[1]}px)` : undefined }}>
      {children}
    </svg>
  );
}

export type Shapes = ReadonlyMap<string, Shape | null>;

export interface Named { id: string; x: number; y: number; text: string }

export const Ghosts = memo(function Ghosts({ items, names, size, px, shapes }: { items: Item[]; names: Named[]; size: number; px: number; shapes: Shapes }) {
  return (
    <g>
      {items.map((i) => <polygon key={i.id} points={i.footprint.map((q) => q.join(",")).join(" ")} className={FILL[i.kind]} strokeWidth={3} vectorEffect="non-scaling-stroke" />)}
      {items.map((i) => <Look key={i.id} item={i} px={px} shape={(i.machine_id && shapes.get(i.machine_id)) || null} />)}
      {names.map((n) => (
        <text key={n.id} x={n.x} y={n.y} fontSize={size} textAnchor="middle" dominantBaseline="middle" strokeWidth={size / 4} paintOrder="stroke" className="fill-ink stroke-surface">{n.text}</text>
      ))}
    </g>
  );
});
