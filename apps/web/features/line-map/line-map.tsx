"use client";
/** The line drawn to scale (brief 310): pan by dragging or with the arrow keys, zoom by wheel, pinch, buttons or + and -,
 *  0 fits the screen. It flies to the area or machine in view (at once with reduced motion), and its labels never cover
 *  each other (brief 340). Read-only: a picture of the plant, nothing is sent to it. */
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Button, cx } from "@/components/ui/primitives";
import type { Underlay } from "../layout-import/types";
import type { LiveMachine } from "../live/types";
import { MarkChips } from "../map-overlays/controls";
import type { Marks } from "../map-overlays/types";
import { arrange, type Anchor } from "./arrange";
import { Drawing } from "./drawing";
import { along, between, bounds, bufferFill, ease, fitView, frameView, linkPath, machineItems, panBy, reveal, scaleBar, screenBox, toScreen, zoomAt, type Size, type View } from "./geometry";
import { PRIORITY } from "./focus";
import { AreaWords, MachineWords } from "./label-body";
import type { PictureProps } from "./line-view";
import { MachineBox } from "./machine-box";
import { statusOf } from "./state";
import type { Layout } from "./types";

const MIN_HIT_PX = 44;
const LABEL = "invisible absolute left-0 top-0 w-max";
const PAN_STEP = 60;
const FLIGHT_MS = 700;

export function LineMap({ layout, machines, constraintId, kiosk = false, startedAt, marks, underlay, labels, areaLabels, focus, selected, minutes, onSelect, onArea }: PictureProps & {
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
  const latest = useRef(view);
  useEffect(() => { latest.current = view; });

  // Fly to the area or machine in view, or back to the whole line. Only a change of place moves the map: a resize
  // keeps what the person panned and zoomed.
  const focusKey = focus?.join() ?? "";
  const measured = size != null;
  const room = useRef(size);
  useEffect(() => { room.current = size; });
  const flown = useRef<string | null>(null);
  useEffect(() => {
    const now = room.current;
    if (!now || flown.current === focusKey) return;
    const first = flown.current === null;
    if (first && !focusKey) { flown.current = focusKey; return; }
    const fitted = fitView(layout, now);
    const points = machineItems(layout).filter((i) => focusKey.split(",").includes(i.machine_id!)).flatMap((i) => i.footprint);
    const to = points.length ? frameView(points, fitted, now) : null;
    const from = latest.current ?? fitted;
    const instant = first || window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let frameId = 0, start = 0;
    const step = (at: number) => {
      start ||= at;
      flown.current = focusKey;
      const t = instant ? 1 : (at - start) / FLIGHT_MS;
      setMoved(t >= 1 ? to : between(from, to ?? fitted, ease(t)));
      if (t < 1) frameId = requestAnimationFrame(step);
    };
    frameId = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frameId);
  }, [focusKey, measured]); // eslint-disable-line react-hooks/exhaustive-deps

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

  // After every drawing: measure the words again and put them where none covers another.
  const words = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (!view || !words.current) return;
    const spots = new Map<string, Anchor>();
    const middle = (footprint: ReadonlyArray<[number, number]>): Anchor => {
      const b = bounds(footprint);
      const [x, y] = toScreen(view, [b.x + b.w / 2, b.y + b.h / 2]);
      return { x, y, centred: true };
    };
    for (const i of layout.items) {
      if (i.machine_id) spots.set(`m:${i.machine_id}`, middle(i.footprint));
      if (i.kind === "label") spots.set(`t:${i.id}`, middle(i.footprint));
    }
    for (const a of areaLabels) {
      spots.set(`a:${a.id}`, middle(layout.items.filter((i) => i.machine_id && a.machineIds.includes(i.machine_id)).flatMap((i) => i.footprint)));
    }
    for (const link of layout.links) {
      const path = linkPath(link, items);
      if (!path) continue;
      const [x, y] = toScreen(view, along(path, 0.5).at);
      spots.set(`b:${link.id}`, { x, y: y + 20, centred: true });
    }
    arrange(words.current, (key) => spots.get(key) ?? null, new Map());
  });

  return (
    <div className="relative">
      <div ref={frame} tabIndex={kiosk ? -1 : 0} role="region" data-line-map data-draw-ms={drawMs ?? undefined}
        aria-label="Line map. Arrow keys move it, plus and minus zoom, 0 fits it to the screen; Tab goes from machine to machine."
        onKeyDown={onKeyDown} onPointerMove={onPointerMove} onPointerUp={lift} onPointerCancel={lift} onPointerLeave={lift}
        onPointerDown={(e) => {
          if ((e.target as Element).closest("button, a, [data-machine], [data-map-label]")) return;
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
            {machineItems(layout).map((i) => (
              <MachineBox key={i.id} machineId={i.machine_id!} name={i.machine_name ?? i.label} onSelect={kiosk ? undefined : onSelect}
                status={statusOf(byMachine.get(i.machine_id!))} constraint={i.machine_id === constraintId}
                selected={i.machine_id === selected} marks={marks?.get(i.machine_id!)}
                box={screenBox(view, i.footprint, MIN_HIT_PX)}
                onFocus={() => size && change((v) => reveal(v, screenBox(v, i.footprint, MIN_HIT_PX), size))} />
            ))}
          </>
        )}
        {/* The words of the map, over it and clear of each other; the boxes and the list say the same to a screen reader. */}
        <div ref={words} aria-hidden className="pointer-events-none absolute inset-0">
          {view && machineItems(layout).map((i) => {
            const id = i.machine_id!, priority = labels.get(id), chips = marks?.get(id);
            if (priority === undefined && !chips?.length) return null;
            // A press goes through to the machine's own button under its label.
            return (
              <div key={id} data-map-label={`m:${id}`} data-priority={priority ?? PRIORITY.other} className={cx(LABEL, "max-w-44 max-md:max-w-40")}>
                {priority !== undefined
                  ? <MachineWords name={i.machine_name ?? i.label} status={statusOf(byMachine.get(id))} constraint={id === constraintId} marks={chips} minutes={minutes.get(id) ?? null} />
                  : <MarkChips marks={chips!} />}
              </div>
            );
          })}
          {view && areaLabels.map((a) => (
            <div key={a.id} data-map-label={`a:${a.id}`} data-priority={PRIORITY.area} onClick={() => !kiosk && onArea(a.id)}
              className={cx(LABEL, "max-w-48", !kiosk && "pointer-events-auto cursor-pointer")}>
              <AreaWords name={a.name} summary={a.summary} />
            </div>
          ))}
          {view && layout.items.filter((i) => i.kind === "label" && i.label).map((i) => (
            <span key={i.id} data-label data-map-label={`t:${i.id}`} data-priority={PRIORITY.buffer} className={cx(LABEL, "whitespace-nowrap text-xs text-ink-muted")}>{i.label}</span>
          ))}
          {/* On the whole of a long line the buffer texts would bury the names: they come back in an area. */}
          {view && !areaLabels.length && layout.links.map((link) => {
            const path = linkPath(link, items);
            const fill = path && bufferFill(link.buffer_units, liveByItem.get(link.from_item), liveByItem.get(link.to_item));
            if (!fill) return null;
            return (
              <span key={link.id} data-buffer data-map-label={`b:${link.id}`} data-priority={PRIORITY.buffer} title={fill.text}
                className={cx(LABEL, "whitespace-nowrap rounded bg-surface px-1 text-xs text-ink-muted")}>
                {fill.text}
              </span>
            );
          })}
        </div>
        {bar && (
          <div data-scale-bar data-avoid className="pointer-events-none absolute bottom-2 left-2 rounded bg-surface px-2 py-1 text-xs text-ink">
            <div className="h-1.5 border-x-2 border-b-2 border-ink" style={{ width: bar.px }} />
            <span className="tabular-nums">{bar.label}</span>
          </div>
        )}
      </div>
      {!kiosk && (
        <div data-avoid className="absolute right-2 top-2 flex gap-1">
          <Button size="sm" aria-label="Zoom in" onClick={() => zoom(1.25)}>+</Button>
          <Button size="sm" aria-label="Zoom out" onClick={() => zoom(0.8)}>−</Button>
          <Button size="sm" disabled={moved === null} onClick={() => setMoved(null)}>Fit to screen</Button>
        </div>
      )}
    </div>
  );
}
