"use client";
/** The line drawn to scale (brief 310): pan by dragging or with the arrow keys, zoom by wheel, pinch, buttons or + and -,
 *  0 fits the screen. Read-only: a picture of the plant, nothing is sent to it. */
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Button, cx } from "@/components/ui/primitives";
import type { Underlay } from "../layout-import/types";
import type { LiveMachine } from "../live/types";
import type { Marks } from "../map-overlays/types";
import { Drawing } from "./drawing";
import { along, bounds, bufferFill, fitView, linkPath, machineItems, panBy, reveal, scaleBar, screenBox, toScreen, zoomAt, type Size, type View } from "./geometry";
import { MachineBox } from "./machine-box";
import { statusOf } from "./state";
import type { Layout } from "./types";

const MIN_HIT_PX = 44;
const PAN_STEP = 60;

export function LineMap({ layout, machines, constraintId, kiosk = false, startedAt, marks, underlay }: {
  layout: Layout; machines: ReadonlyArray<LiveMachine>; constraintId: string | null; kiosk?: boolean;
  /** performance.now() when the layout arrived: the first drawing reports how long it took (data-draw-ms). */
  startedAt?: number;
  /** Overlay marks by machine (brief 313). */
  marks?: Marks;
  /** The plant's own drawing, shown faintly behind (brief 317). */
  underlay?: Underlay | null;
}) {
  const frame = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState<Size | null>(null);
  const [moved, setMoved] = useState<View | null>(null);           // null: fit to screen, also after a resize
  const [drawMs, setDrawMs] = useState<number | null>(null);
  const fingers = useRef(new Map<number, [number, number]>());

  useLayoutEffect(() => {
    const el = frame.current!;
    const measure = () => setSize({ width: el.clientWidth, height: el.clientHeight });
    measure();
    const watch = new ResizeObserver(measure);
    watch.observe(el);
    return () => watch.disconnect();
  }, []);

  const fit = size ? fitView(layout, size) : null;
  const view = moved ?? fit;
  const drawn = view != null;
  useEffect(() => {
    if (!drawn || startedAt == null) return;
    const id = requestAnimationFrame(() => setDrawMs((d) => d ?? Math.round(performance.now() - startedAt)));
    return () => cancelAnimationFrame(id);
  }, [drawn, startedAt]);

  const change = useCallback((next: (v: View, fitted: View) => View) => {
    if (!size) return;
    const fitted = fitView(layout, size);
    setMoved((v) => next(v ?? fitted, fitted));
  }, [layout, size]);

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

  const onPointerMove = (e: React.PointerEvent) => {
    const from = fingers.current.get(e.pointerId);
    if (!from) return;
    const to: [number, number] = [e.clientX, e.clientY];
    const other = [...fingers.current].find(([id]) => id !== e.pointerId)?.[1];
    fingers.current.set(e.pointerId, to);
    if (!other) return change((v) => panBy(v, to[0] - from[0], to[1] - from[1]));
    const r = frame.current!.getBoundingClientRect();
    const was = Math.hypot(from[0] - other[0], from[1] - other[1]), is = Math.hypot(to[0] - other[0], to[1] - other[1]);
    if (was > 0) change((v, f) => zoomAt(v, f, is / was, (to[0] + other[0]) / 2 - r.left, (to[1] + other[1]) / 2 - r.top));
  };
  const lift = (e: React.PointerEvent) => { fingers.current.delete(e.pointerId); };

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

  const byMachine = new Map(machines.map((m) => [m.id, m]));
  const liveByItem = new Map(layout.items.flatMap((i) => {
    const m = i.machine_id ? byMachine.get(i.machine_id) : undefined;
    return m ? [[i.id, m] as const] : [];
  }));
  const items = new Map(layout.items.map((i) => [i.id, i]));
  const bar = view ? scaleBar(view.scale) : null;

  return (
    <div className="relative">
      <div ref={frame} tabIndex={kiosk ? -1 : 0} role="region" data-line-map data-draw-ms={drawMs ?? undefined}
        aria-label="Line map. Arrow keys move it, plus and minus zoom, 0 fits it to the screen; Tab goes from machine to machine."
        onKeyDown={onKeyDown} onPointerMove={onPointerMove} onPointerUp={lift} onPointerCancel={lift} onPointerLeave={lift}
        onPointerDown={(e) => {
          if ((e.target as Element).closest("button, a, [data-machine]")) return;
          e.currentTarget.setPointerCapture(e.pointerId);
          fingers.current.set(e.pointerId, [e.clientX, e.clientY]);
        }}
        // The browser scrolls a clipped box to show a focused child; the map pans instead.
        onScroll={(e) => { e.currentTarget.scrollTop = 0; e.currentTarget.scrollLeft = 0; }}
        className={cx("relative touch-none select-none overflow-hidden bg-surface-sunken", !kiosk && "cursor-grab rounded-lg border border-line")}
        style={{ height: kiosk ? "calc(100vh - 9rem)" : "min(70vh, 44rem)" }}>
        {view && (
          <>
            <Drawing layout={layout} view={view} liveByItem={liveByItem} underlay={underlay} />
            {layout.items.filter((i) => i.kind === "label" && i.label).map((i) => {
              const b = bounds(i.footprint);
              const [x, y] = toScreen(view, [b.x, b.y]);
              return <span key={i.id} data-label className="pointer-events-none absolute whitespace-nowrap text-xs text-ink-muted" style={{ left: x, top: y }}>{i.label}</span>;
            })}
            {layout.links.map((link) => {
              const path = linkPath(link, items);
              const fill = path && bufferFill(link.buffer_units, liveByItem.get(link.from_item), liveByItem.get(link.to_item));
              if (!path || !fill) return null;
              const [x, y] = toScreen(view, along(path, 0.5).at);
              // Room for the text between the machines only when zoomed in; the list below says it either way.
              const room = Math.hypot(path[path.length - 1][0] - path[0][0], path[path.length - 1][1] - path[0][1]) * view.scale;
              return (
                <span key={link.id} data-buffer title={fill.text} style={{ left: x, top: y + 10 }}
                  className={cx("pointer-events-none absolute -translate-x-1/2 whitespace-nowrap rounded bg-surface px-1 text-xs text-ink-muted", room < 90 && "sr-only")}>
                  {fill.text}
                </span>
              );
            })}
            {machineItems(layout).map((i) => (
              <MachineBox key={i.id} machineId={i.machine_id!} name={i.machine_name ?? i.label} kiosk={kiosk}
                status={statusOf(byMachine.get(i.machine_id!))} constraint={i.machine_id === constraintId}
                marks={marks?.get(i.machine_id!)}
                box={screenBox(view, i.footprint, MIN_HIT_PX)}
                onFocus={() => size && change((v) => reveal(v, screenBox(v, i.footprint, MIN_HIT_PX), size))} />
            ))}
          </>
        )}
        {bar && (
          <div data-scale-bar className="pointer-events-none absolute bottom-2 left-2 rounded bg-surface px-2 py-1 text-xs text-ink">
            <div className="h-1.5 border-x-2 border-b-2 border-ink" style={{ width: bar.px }} />
            <span className="tabular-nums">{bar.label}</span>
          </div>
        )}
      </div>
      {!kiosk && (
        <div className="absolute right-2 top-2 flex gap-1">
          <Button size="sm" aria-label="Zoom in" onClick={() => zoom(1.25)}>+</Button>
          <Button size="sm" aria-label="Zoom out" onClick={() => zoom(0.8)}>−</Button>
          <Button size="sm" disabled={moved === null} onClick={() => setMoved(null)}>Fit to screen</Button>
        </div>
      )}
    </div>
  );
}
