"use client";
/**
 * The drawing as SVG, in millimetres. Dragging an item moves it, its two handles size and turn it, an empty drag pans (or
 * draws, with a shape tool). A drag is previewed here and becomes one undo step when the pointer is let go.
 */
import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent as ReactPointerEvent } from "react";
import { UnderlayImage } from "@/features/layout-import/switch";
import type { Underlay } from "@/features/layout-import/types";
import { addShape, bounds, centre, frame, linkPoints, moveItem, resizeTo, rotateTo, type ShapeKind } from "./logic";
import type { Drawing, Item, Point } from "./types";

export type Tool = "select" | "link" | ShapeKind;
export interface View { x: number; y: number; w: number; h: number }

export const fitView = (d: Drawing): View => {
  const pad = Math.max(d.width_mm, d.depth_mm) * 0.03;
  return { x: -pad, y: -pad, w: d.width_mm + pad * 2, h: d.depth_mm + pad * 2 };
};

const FILL: Record<Item["kind"], string> = {
  machine: "fill-accent-soft stroke-accent-strong", conveyor: "fill-status-mature-soft stroke-status-mature",
  zone: "fill-surface-sunken stroke-line-strong", wall: "fill-ink-muted stroke-ink", label: "fill-surface stroke-line",
};

type Drag =
  | { kind: "move" | "resize" | "rotate"; id: string; from: Point }
  | { kind: "draw"; shape: ShapeKind; from: Point }
  | { kind: "pan"; from: Point; view: View };

interface Props {
  drawing: Drawing;
  view: View;
  onView: (v: View) => void;
  tool: Tool;
  grid: number;
  selected: string | null;
  linkFrom: string | null;
  flagged: ReadonlySet<string>;
  editable: boolean;
  newId: () => string;
  onSelect: (id: string | null) => void;
  onLinkPick: (id: string) => void;
  onCommit: (next: Drawing) => void;
  onKey: (e: KeyboardEvent, id: string) => void;
  underlay?: Underlay | null;
}

export function Canvas(p: Props) {
  const svg = useRef<SVGSVGElement>(null);
  const drag = useRef<Drag | null>(null);
  const press = useRef<[number, number] | null>(null);   // where the pointer went down, until it has really moved
  const [preview, setPreview] = useState<Drawing | null>(null);
  const shown = preview ?? p.drawing;
  const { view, onView } = p;
  const unit = view.w / 100;

  const toMm = (e: { clientX: number; clientY: number }): Point => {
    const m = svg.current!.getScreenCTM()!.inverse();
    const q = new DOMPoint(e.clientX, e.clientY).matrixTransform(m);
    return [q.x, q.y];
  };

  // The wheel zooms about the pointer. A native listener, because React's is passive and could not stop the page scrolling.
  useEffect(() => {
    const el = svg.current;
    if (!el) return;
    const wheel = (e: WheelEvent) => {
      e.preventDefault();
      const [x, y] = toMm(e), k = e.deltaY > 0 ? 1.15 : 1 / 1.15;
      onView({ x: x - (x - view.x) * k, y: y - (y - view.y) * k, w: view.w * k, h: view.h * k });
    };
    el.addEventListener("wheel", wheel, { passive: false });
    return () => el.removeEventListener("wheel", wheel);
  }, [view, onView]);

  const start = (e: ReactPointerEvent, d: Drag) => {
    e.stopPropagation();
    press.current = [e.clientX, e.clientY];
    drag.current = d;
    svg.current!.setPointerCapture(e.pointerId);
  };

  const next = (d: Drag, at: Point): Drawing | null => {
    if (d.kind === "pan") return null;
    if (d.kind === "draw") return addShape(p.drawing, "preview", d.shape, d.from, at, p.grid);
    if (d.kind === "move") return moveItem(p.drawing, d.id, at[0] - d.from[0], at[1] - d.from[1], p.grid);
    if (d.kind === "resize") return resizeTo(p.drawing, d.id, at, p.grid);
    return rotateTo(p.drawing, d.id, d.from, at, p.grid);
  };

  /** A value still being typed in the side panel is committed before the selection changes under it. */
  const settle = () => (document.activeElement as HTMLElement | null)?.closest?.("input")?.blur();

  /** A click is not a drag: within a few pixels nothing moves, so picking an off-grid item never snaps it. */
  const still = (e: ReactPointerEvent) => !!press.current && Math.hypot(e.clientX - press.current[0], e.clientY - press.current[1]) < 3;

  const onDown = (e: ReactPointerEvent) => {
    if (e.button > 1) return;
    settle();
    const at = toMm(e);
    if (p.editable && e.button === 0 && p.tool !== "select" && p.tool !== "link") return start(e, { kind: "draw", shape: p.tool, from: at });
    p.onSelect(null);
    start(e, { kind: "pan", from: [e.clientX, e.clientY], view });
  };

  const onItemDown = (e: ReactPointerEvent, id: string) => {
    if (!p.editable || e.button !== 0) return;
    settle();
    if (p.tool === "link") { e.stopPropagation(); return p.onLinkPick(id); }
    if (p.tool !== "select") return;
    p.onSelect(id);
    start(e, { kind: "move", id, from: toMm(e) });
  };

  const onMove = (e: ReactPointerEvent) => {
    const d = drag.current;
    if (!d || still(e)) return;
    press.current = null;
    if (d.kind === "pan") {
      const scale = svg.current!.getScreenCTM()!.a;
      return onView({ ...d.view, x: d.view.x - (e.clientX - d.from[0]) / scale, y: d.view.y - (e.clientY - d.from[1]) / scale });
    }
    setPreview(next(d, toMm(e)));
  };

  const onUp = (e: ReactPointerEvent) => {
    const d = drag.current;
    drag.current = null;
    setPreview(null);
    if (!d || d.kind === "pan" || still(e)) return;
    const done = next(d, toMm(e));
    if (!done || done === p.drawing) return;
    if (d.kind !== "draw") return p.onCommit(done);
    const id = p.newId();
    p.onCommit({ ...done, items: done.items.map((i) => (i.id === "preview" ? { ...i, id } : i)) });
    p.onSelect(id);
  };

  const byId = new Map(shown.items.map((i) => [i.id, i]));
  const chosen = p.editable && p.tool === "select" && p.selected ? byId.get(p.selected) : undefined;
  const handles = chosen ? frame(chosen) : null;
  const up = handles && chosen ? (() => {
    const a = (chosen.rotation_deg * Math.PI) / 180;
    return [handles.top[0] + Math.sin(a) * unit * 3, handles.top[1] - Math.cos(a) * unit * 3] as Point;
  })() : null;

  return (
    <svg ref={svg} viewBox={`${view.x} ${view.y} ${view.w} ${view.h}`} role="group" aria-label="Line layout drawing" data-testid="layout-canvas"
      className={`block aspect-video w-full touch-none select-none rounded-lg border border-line bg-surface ${p.tool === "select" ? "cursor-default" : "cursor-crosshair"}`}
      onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={() => { drag.current = null; setPreview(null); }}>
      <defs>
        {p.grid > 0 && (
          <pattern id="layout-grid" width={Math.max(p.grid, 500)} height={Math.max(p.grid, 500)} patternUnits="userSpaceOnUse">
            <path d={`M ${Math.max(p.grid, 500)} 0 H 0 V ${Math.max(p.grid, 500)}`} fill="none" className="stroke-line" vectorEffect="non-scaling-stroke" />
          </pattern>
        )}
        <marker id="layout-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M0 0 L10 5 L0 10 z" className="fill-ink" />
        </marker>
      </defs>
      {p.underlay && <UnderlayImage underlay={p.underlay} />}
      <rect x={0} y={0} width={shown.width_mm} height={shown.depth_mm} fill={p.grid > 0 ? "url(#layout-grid)" : "none"} className="stroke-line-strong" vectorEffect="non-scaling-stroke" />
      {shown.items.slice().sort((a, b) => a.z - b.z).map((it) => {
        const c = centre(it.footprint), on = p.selected === it.id || p.linkFrom === it.id;
        return (
          <g key={it.id} data-item={it.label || it.kind} data-kind={it.kind} data-x={Math.round(bounds(it.footprint).x)}
            tabIndex={p.editable ? 0 : undefined} role={p.editable ? "button" : "img"} aria-pressed={p.editable ? on : undefined}
            aria-label={`${it.kind} ${it.label}`.trim()} onFocus={() => p.editable && p.tool === "select" && p.onSelect(it.id)}
            onKeyDown={(e) => p.onKey(e, it.id)} onPointerDown={(e) => onItemDown(e, it.id)}
            className={`focus-visible:outline-none ${p.editable ? "cursor-move" : ""}`}>
            <polygon points={it.footprint.map((q) => q.join(",")).join(" ")} vectorEffect="non-scaling-stroke"
              className={`${FILL[it.kind]} ${p.flagged.has(it.id) ? "stroke-danger" : ""}`} strokeWidth={on ? 3 : p.flagged.has(it.id) ? 2.5 : 1}
              strokeDasharray={it.kind === "zone" ? "6 4" : undefined} />
            {it.label && it.kind !== "wall" && it.kind !== "conveyor" && (
              // A zone's name sits at its top and a machine's under its box, clear of the belts that run between them.
              <text x={c[0]} y={it.kind === "zone" ? bounds(it.footprint).y + unit * 1.6 : it.kind === "machine" ? bounds(it.footprint).y + bounds(it.footprint).d + unit * 1.4 : c[1]}
                fontSize={unit * 1.2} textAnchor="middle"
                dominantBaseline="middle" className="pointer-events-none fill-ink">{it.label}</text>
            )}
          </g>
        );
      })}
      {shown.links.map((l) => {
        const a = byId.get(l.from_item), b = byId.get(l.to_item);
        if (!a || !b) return null;
        const points = linkPoints(l, a, b);
        return (
          <polyline key={l.id} data-link points={points.map((q) => q.join(",")).join(" ")} fill="none" markerEnd="url(#layout-arrow)"
            className="pointer-events-none stroke-ink" strokeWidth={1.5} vectorEffect="non-scaling-stroke"
            strokeDasharray={l.kind === "product" ? undefined : "4 4"} />
        );
      })}
      {chosen && handles && up && (
        <g>
          <line x1={handles.top[0]} y1={handles.top[1]} x2={up[0]} y2={up[1]} className="stroke-focus" vectorEffect="non-scaling-stroke" />
          <circle data-handle="rotate" cx={up[0]} cy={up[1]} r={unit * 0.7} className="cursor-grab fill-surface stroke-focus" strokeWidth={2} vectorEffect="non-scaling-stroke"
            onPointerDown={(e) => start(e, { kind: "rotate", id: chosen.id, from: toMm(e) })} />
          <rect data-handle="resize" x={handles.far[0] - unit * 0.7} y={handles.far[1] - unit * 0.7} width={unit * 1.4} height={unit * 1.4}
            className="cursor-nwse-resize fill-surface stroke-focus" strokeWidth={2} vectorEffect="non-scaling-stroke"
            onPointerDown={(e) => start(e, { kind: "resize", id: chosen.id, from: toMm(e) })} />
        </g>
      )}
    </svg>
  );
}
