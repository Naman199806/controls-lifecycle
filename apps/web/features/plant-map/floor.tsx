"use client";
/** The plant drawn to scale (brief 316): the CAD background and one box per line, coloured and worded by state and OEE.
 *  A line is a link to its line map. Drag or arrow keys move, buttons or + and - zoom, 0 fits. */
import Link from "next/link";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Button, cx } from "@/components/ui/primitives";
import { fitView, panBy, points, reveal, scaleBar, screenBox, zoomAt, type Size, type View } from "../line-map/geometry";
import { MAP_STATES } from "../line-map/state";
import { backgroundHref, fitDrawing, lineSentence, lineWidth, mapState, oeeText, outlineBox, svgSize } from "./logic";
import type { LineStateRow, PlantMap, PlantMapLine } from "./types";

const PAN_STEP = 60;
const OEE_TONE: Record<string, string> = { high: "text-success", middle: "text-ink", low: "text-danger", none: "text-ink-muted" };

export const lineMapHref = (lineId: string) => `/lines/${encodeURIComponent(lineId)}/map`;

export function LineWords({ line, state }: { line: PlantMapLine; state?: LineStateRow }) {
  const s = MAP_STATES[mapState(state?.state)];
  return (
    <>
      <span className="max-w-full truncate font-semibold text-ink">{line.name}</span>
      <span className={cx("max-w-full truncate font-semibold", s.pill)}>{s.glyph} {s.label}</span>
      <span data-oee={line.oee_band} className={cx("max-w-full truncate tabular-nums", OEE_TONE[line.oee_band])}>{oeeText(line.oee, line.oee_band)}</span>
    </>
  );
}

export function PlantFloor({ plan, lines, states }: {
  plan: NonNullable<PlantMap["plan"]>; lines: ReadonlyArray<PlantMapLine>; states: ReadonlyMap<string, LineStateRow>;
}) {
  const frame = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState<Size | null>(null);
  const [moved, setMoved] = useState<View | null>(null);
  const from = useRef<[number, number] | null>(null);

  useLayoutEffect(() => {
    const el = frame.current!;
    const measure = () => setSize({ width: el.clientWidth, height: el.clientHeight });
    measure();
    const watch = new ResizeObserver(measure);
    watch.observe(el);
    return () => watch.disconnect();
  }, []);

  const view = moved ?? (size ? fitView(plan, size) : null);
  const change = useCallback((next: (v: View, fitted: View) => View) => {
    if (!size) return;
    const fitted = fitView(plan, size);
    setMoved((v) => next(v ?? fitted, fitted));
  }, [plan, size]);
  const zoom = (factor: number) => size && change((v, f) => zoomAt(v, f, factor, size.width / 2, size.height / 2));

  // React's wheel listener is passive, so the page would scroll under the map.
  useEffect(() => {
    const el = frame.current!;
    const wheel = (e: WheelEvent) => {
      e.preventDefault();
      const r = el.getBoundingClientRect();
      change((v, f) => zoomAt(v, f, Math.exp(-e.deltaY / 500), e.clientX - r.left, e.clientY - r.top));
    };
    el.addEventListener("wheel", wheel, { passive: false });
    return () => el.removeEventListener("wheel", wheel);
  }, [change]);

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.target !== e.currentTarget) return;
    const pans: Record<string, [number, number]> = { ArrowLeft: [PAN_STEP, 0], ArrowRight: [-PAN_STEP, 0], ArrowUp: [0, PAN_STEP], ArrowDown: [0, -PAN_STEP] };
    if (pans[e.key]) change((v) => panBy(v, ...pans[e.key]));
    else if (e.key === "+" || e.key === "=") zoom(1.25);
    else if (e.key === "-") zoom(0.8);
    else if (e.key === "0") setMoved(null);
    else return;
    e.preventDefault();
  };

  const drawn = svgSize(plan.background_svg)?.[0];
  const line = view && drawn ? lineWidth((view.scale * plan.width_mm) / drawn) : undefined;
  const href = useMemo(() => backgroundHref(plan.background_svg, line), [plan.background_svg, line]);
  const bar = view ? scaleBar(view.scale) : null;
  return (
    <div className="relative">
      <div ref={frame} tabIndex={0} role="region" data-plant-map
        aria-label="Plant map. Arrow keys move it, plus and minus zoom, 0 fits it to the screen; Tab goes from line to line."
        onKeyDown={onKeyDown}
        onPointerDown={(e) => {
          if ((e.target as Element).closest("a, button")) return;
          e.currentTarget.setPointerCapture(e.pointerId);
          from.current = [e.clientX, e.clientY];
        }}
        onPointerMove={(e) => {
          if (!from.current) return;
          const [x, y] = from.current;
          from.current = [e.clientX, e.clientY];
          change((v) => panBy(v, e.clientX - x, e.clientY - y));
        }}
        onPointerUp={() => { from.current = null; }} onPointerCancel={() => { from.current = null; }}
        // The browser scrolls a clipped box to show a focused child; the map pans instead.
        onScroll={(e) => { e.currentTarget.scrollTop = 0; e.currentTarget.scrollLeft = 0; }}
        className="relative cursor-grab touch-none select-none overflow-hidden rounded-lg border border-line bg-surface-sunken"
        style={{ height: "min(70vh, 44rem)" }}>
        {view && (
          <>
            <div data-background className="pointer-events-none absolute border border-line bg-surface"
              style={{ left: view.tx, top: view.ty, width: plan.width_mm * view.scale, height: plan.depth_mm * view.scale }}>
              {/* The server's drawing as an image: nothing in it can run. */}
              {/* eslint-disable-next-line @next/next/no-img-element */}
              {href && <img src={href} alt="" draggable={false} className="h-full w-full" />}
            </div>
            {lines.filter((l) => l.footprint).map((l) => {
              const inPlan = outlineBox(l.footprint!);
              const at = screenBox(view, l.footprint as [number, number][], 44);
              const state = states.get(l.line_id);
              return (
                <Link key={l.line_id} href={lineMapHref(l.line_id)} data-line={l.line_id} data-state={mapState(state?.state)}
                  title={lineSentence(l, state)}
                  onFocus={() => size && change((v) => reveal(v, screenBox(v, l.footprint as [number, number][], 44), size))}
                  className={cx("absolute block overflow-hidden rounded-md border-2 text-xs", MAP_STATES[mapState(state?.state)].box)}
                  style={{ left: at.x, top: at.y, width: at.w, height: at.h }}>
                  {l.drawing && (
                    <svg aria-hidden className="absolute inset-0 h-full w-full opacity-60" viewBox={`0 0 ${inPlan.w} ${inPlan.h}`} preserveAspectRatio="xMidYMid meet">
                      {fitDrawing(inPlan, l.drawing).map((s, i) => (
                        <polygon key={i} data-shape={s.kind} points={points(s.points)} className="fill-surface stroke-line-strong" vectorEffect="non-scaling-stroke" />
                      ))}
                    </svg>
                  )}
                  <span className="relative flex h-full flex-col items-center justify-center px-1 text-center leading-tight">
                    <span className="flex max-w-full flex-col items-center rounded bg-surface px-1.5 py-0.5"><LineWords line={l} state={state} /></span>
                    {l.marks.length > 0 && <span className="sr-only">Not compared: {l.marks.join("; ")}</span>}
                  </span>
                </Link>
              );
            })}
          </>
        )}
        {bar && (
          <div data-scale-bar className="pointer-events-none absolute bottom-2 left-2 rounded bg-surface px-2 py-1 text-xs text-ink">
            <div className="h-1.5 border-x-2 border-b-2 border-ink" style={{ width: bar.px }} />
            <span className="tabular-nums">{bar.label}</span>
          </div>
        )}
      </div>
      <div className="absolute right-2 top-2 flex gap-1">
        <Button size="sm" aria-label="Zoom in" onClick={() => zoom(1.25)}>+</Button>
        <Button size="sm" aria-label="Zoom out" onClick={() => zoom(0.8)}>−</Button>
        <Button size="sm" disabled={moved === null} onClick={() => setMoved(null)}>Fit to screen</Button>
      </div>
    </div>
  );
}

/** The same lines as a list: phones, and lines that are not on the plan. */
export function LineList({ label, lines, states }: { label: string; lines: ReadonlyArray<PlantMapLine>; states: ReadonlyMap<string, LineStateRow> }) {
  return (
    <ul aria-label={label} className="space-y-2">
      {lines.map((l) => {
        const state = states.get(l.line_id);
        return (
          <li key={l.line_id}>
            <Link href={lineMapHref(l.line_id)} data-line={l.line_id} data-state={mapState(state?.state)}
              className={cx("flex min-h-11 flex-wrap items-center gap-x-4 gap-y-1 rounded-md border-2 px-3 py-2 text-sm", MAP_STATES[mapState(state?.state)].box)}>
              <LineWords line={l} state={state} />
              {l.marks.length > 0 && <span className="w-full text-xs text-ink-muted">Not compared: {l.marks.join("; ")}</span>}
            </Link>
          </li>
        );
      })}
    </ul>
  );
}
