"use client";
/**
 * The drawing as SVG, in millimetres. Dragging an item moves it, its two handles size and turn it, an empty drag pans (or
 * draws, with a shape tool), two fingers pinch and pan. A drag is previewed here and becomes one undo step when the
 * pointer is let go. The bar for what is picked (`bar`) is placed over the drawing, beside it.
 */
import {
  useEffect, useImperativeHandle, useLayoutEffect, useRef, useState, type KeyboardEvent, type PointerEvent as ReactPointerEvent, type ReactNode, type Ref,
} from "react";
import { UnderlayImage } from "@/features/layout-import/switch";
import type { Underlay } from "@/features/layout-import/types";
import { addShape, beltLinks, bounds, centre, frame, linkPoints, moveItem, resizeTo, rotateTo, type ShapeKind } from "./logic";
import type { Drawing, Item, Point } from "./types";
import { mmPerPx, nameRooms, pinchView, placeBar, shortName, toMm, toPx, wheelAction, zoomAt, type Size, type View } from "./view";

const FILL: Record<Item["kind"], string> = {
  machine: "fill-accent-soft stroke-accent-strong", conveyor: "fill-status-mature-soft stroke-status-mature",
  zone: "fill-surface-sunken stroke-line-strong", wall: "fill-ink-muted stroke-ink", label: "fill-surface stroke-line",
};

/* Screen pixels. A finger needs 44 px, and the handles stand off the item so the finger does not hide its corner. */
const HIT_R = 22, DOT_R = 9, ROTATE_OFF = 36, RESIZE_OFF = 20, LABEL = 13;

type Drag =
  | { kind: "move" | "rotate"; id: string; from: Point }
  | { kind: "resize"; id: string; from: Point; grab: Point }
  | { kind: "draw"; shape: ShapeKind; from: Point }
  | { kind: "pan"; from: Point; view: View; deselect: boolean };

export interface CanvasHandle {
  /** The floor position under a point of the screen, or null when it is not over the drawing. */
  floorAt: (clientX: number, clientY: number) => Point | null;
}

interface Props {
  ref?: Ref<CanvasHandle>;
  drawing: Drawing;
  view: View;
  onView: (v: View) => void;
  /** The shape being drawn by dragging, when one of the floor tools is on. */
  draw: ShapeKind | null;
  /** The item a link is being started from: the next item pressed ends it. */
  connecting: string | null;
  grid: number;
  cell: number;
  selected: string | null;
  flagged: ReadonlySet<string>;
  editable: boolean;
  newId: () => string;
  onSelect: (id: string | null) => void;
  onConnect: (id: string) => void;
  onCommit: (next: Drawing) => void;
  onKey: (e: KeyboardEvent, id: string) => void;
  underlay?: Underlay | null;
  /** Controls for what is picked, shown beside it. */
  bar?: ReactNode;
  /** Laid over the drawing (the ways to start an empty floor). */
  children?: ReactNode;
}

export function Canvas({ ref: handle, ...p }: Props) {
  const svg = useRef<SVGSVGElement>(null);
  const wrap = useRef<HTMLDivElement>(null);
  const barBox = useRef<HTMLDivElement>(null);
  const drag = useRef<Drag | null>(null);
  const press = useRef<[number, number] | null>(null);   // where the pointer went down, until it has really moved
  const fingers = useRef(new Map<number, Point>());
  const pinch = useRef<{ view: View; from: [Point, Point] } | null>(null);
  const space = useRef(false);
  const over = useRef(false);
  const [preview, setPreview] = useState<Drawing | null>(null);
  const [moving, setMoving] = useState(false);
  const [size, setSize] = useState<Size>({ w: 900, h: 500 });
  const shown = preview ?? p.drawing;
  const { view, onView } = p;
  const px = mmPerPx(view, size);   // millimetres in one screen pixel

  const local = (e: { clientX: number; clientY: number }): Point => {
    const r = svg.current!.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top];
  };
  const floor = (e: { clientX: number; clientY: number }): Point => toMm(view, size, local(e));

  useImperativeHandle(handle, () => ({
    floorAt: (x, y) => {
      const r = svg.current?.getBoundingClientRect();
      if (!r || x < r.left || x > r.right || y < r.top || y > r.bottom) return null;
      return toMm(view, size, [x - r.left, y - r.top]);
    },
  }), [view, size]);

  useLayoutEffect(() => {
    const el = svg.current;
    if (!el) return;
    const measure = () => { const r = el.getBoundingClientRect(); if (r.width && r.height) setSize({ w: r.width, h: r.height }); };
    measure();
    const watch = new ResizeObserver(measure);
    watch.observe(el);
    return () => watch.disconnect();
  }, []);

  // The wheel scrolls the page unless Ctrl is held (which is also what a trackpad pinch sends) or the drawing is in use.
  // A native listener, because React's is passive and could not stop the page.
  useEffect(() => {
    const el = svg.current;
    if (!el) return;
    const wheel = (e: WheelEvent) => {
      const action = wheelAction(e, !!wrap.current?.contains(document.activeElement) || !!drag.current);
      if (action === "scroll") return;
      e.preventDefault();
      const line = e.deltaMode === 1 ? 16 : 1, dx = e.deltaX * line, dy = e.deltaY * line;
      const r = el.getBoundingClientRect(), at = toMm(view, size, [e.clientX - r.left, e.clientY - r.top]);
      if (action === "zoom") return onView(zoomAt(view, at, Math.exp(dy * (Math.abs(dy) < 50 ? 0.01 : 0.0015))));
      const k = mmPerPx(view, size), side = e.shiftKey && !dx;
      onView({ ...view, x: view.x + (side ? dy : dx) * k, y: view.y + (side ? 0 : dy) * k });
    };
    el.addEventListener("wheel", wheel, { passive: false });
    return () => el.removeEventListener("wheel", wheel);
  }, [view, size, onView]);

  // Space held pans with any drag, as in drawing programs. It must not scroll the page meanwhile.
  useEffect(() => {
    const down = (e: globalThis.KeyboardEvent) => {
      const t = e.target as Element;
      if (e.code !== "Space" || t.closest?.("input, textarea, select, button, a, [role=dialog]")) return;
      if (!wrap.current?.contains(t) && !(over.current && t === document.body)) return;
      space.current = true;
      e.preventDefault();
    };
    const up = (e: globalThis.KeyboardEvent) => { if (e.code === "Space") space.current = false; };
    const gone = () => { space.current = false; };
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    window.addEventListener("blur", gone);
    return () => { window.removeEventListener("keydown", down); window.removeEventListener("keyup", up); window.removeEventListener("blur", gone); };
  }, []);

  const start = (e: ReactPointerEvent, d: Drag) => {
    e.stopPropagation();
    press.current = [e.clientX, e.clientY];
    drag.current = d;
    svg.current!.setPointerCapture(e.pointerId);
  };
  const pan = (e: ReactPointerEvent, deselect: boolean) => start(e, { kind: "pan", from: [e.clientX, e.clientY], view, deselect });
  const drop = () => { drag.current = null; press.current = null; setPreview(null); setMoving(false); };

  const next = (d: Drag, at: Point): Drawing | null => {
    if (d.kind === "pan") return null;
    if (d.kind === "draw") return addShape(p.drawing, "preview", d.shape, d.from, at, p.grid);
    if (d.kind === "move") return moveItem(p.drawing, d.id, at[0] - d.from[0], at[1] - d.from[1], p.grid);
    if (d.kind === "resize") return resizeTo(p.drawing, d.id, [at[0] - d.grab[0], at[1] - d.grab[1]], p.grid);
    return rotateTo(p.drawing, d.id, d.from, at, p.grid);
  };

  /** A value still being typed in a panel is committed before the selection changes under it. */
  const settle = () => (document.activeElement as HTMLElement | null)?.closest?.("input")?.blur();

  /** A click is not a drag: within a few pixels nothing moves, so picking an off-grid item never snaps it. */
  const still = (e: ReactPointerEvent) => !!press.current && Math.hypot(e.clientX - press.current[0], e.clientY - press.current[1]) < (e.pointerType === "touch" ? 8 : 3);

  /** Before any item sees the press: a second finger starts a pinch, Space or the middle button pans. */
  const onDownFirst = (e: ReactPointerEvent) => {
    if (e.pointerType === "touch") {
      // A first finger starts afresh: one lifted where no event reached us must not count towards a pinch.
      if (e.isPrimary) { fingers.current.clear(); pinch.current = null; }
      fingers.current.set(e.pointerId, local(e));
      if (fingers.current.size > 1) {
        e.stopPropagation();
        drop();
        const [a, b] = [...fingers.current.values()];
        pinch.current = { view, from: [a, b] };
        return;
      }
    }
    if (e.button === 1 || (e.button === 0 && space.current)) { e.preventDefault(); pan(e, false); }
  };

  const onDown = (e: ReactPointerEvent) => {
    if (e.button !== 0) return;
    settle();
    if (p.editable && p.draw) return start(e, { kind: "draw", shape: p.draw, from: floor(e) });
    pan(e, true);
  };

  const onItemDown = (e: ReactPointerEvent, it: Item) => {
    if (!p.editable || e.button !== 0 || p.draw) return;
    settle();
    if (p.connecting) { e.stopPropagation(); return p.onConnect(it.id); }
    const picked = p.selected === it.id;
    p.onSelect(it.id);
    // A zone covers much of the floor: until it is picked, dragging on it looks around instead of moving it.
    if (it.kind === "zone" && !picked) return pan(e, false);
    start(e, { kind: "move", id: it.id, from: floor(e) });
  };

  const onMove = (e: ReactPointerEvent) => {
    if (fingers.current.has(e.pointerId)) fingers.current.set(e.pointerId, local(e));
    if (pinch.current) {
      const [a, b] = [...fingers.current.values()];
      if (a && b) onView(pinchView(pinch.current.view, size, pinch.current.from, [a, b]));
      return;
    }
    const d = drag.current;
    if (!d || still(e)) return;
    press.current = null;
    if (d.kind === "pan") {
      const k = mmPerPx(d.view, size);
      return onView({ ...d.view, x: d.view.x - (e.clientX - d.from[0]) * k, y: d.view.y - (e.clientY - d.from[1]) * k });
    }
    setMoving(true);
    setPreview(next(d, floor(e)));
  };

  const onUp = (e: ReactPointerEvent) => {
    fingers.current.delete(e.pointerId);
    if (pinch.current) { if (fingers.current.size < 2) pinch.current = null; return; }
    const d = drag.current, tap = still(e);
    drop();
    if (!d) return;
    if (d.kind === "pan") { if (tap && d.deselect) p.onSelect(null); return; }
    if (tap) return;
    const done = next(d, floor(e));
    if (!done || done === p.drawing) return;
    if (d.kind !== "draw") return p.onCommit(done);
    const id = p.newId();
    p.onCommit({ ...done, items: done.items.map((i) => (i.id === "preview" ? { ...i, id } : i)) });
    p.onSelect(id);
  };

  const onCancel = (e: ReactPointerEvent) => {
    fingers.current.delete(e.pointerId);
    if (fingers.current.size < 2) pinch.current = null;
    drop();
  };

  const byId = new Map(shown.items.map((i) => [i.id, i]));
  const chosen = p.editable && !p.draw && p.selected ? byId.get(p.selected) : undefined;
  const handles = chosen ? (() => {
    const f = frame(chosen), a = (chosen.rotation_deg * Math.PI) / 180;
    const off = (at: Point, dx: number, dy: number): Point => [at[0] + (dx * Math.cos(a) - dy * Math.sin(a)) * px, at[1] + (dx * Math.sin(a) + dy * Math.cos(a)) * px];
    return { top: f.top, far: f.far, turn: off(f.top, 0, -ROTATE_OFF), size: off(f.far, RESIZE_OFF, RESIZE_OFF) };
  })() : null;
  // Belts that no conveyor draws are picked by their own line.
  const covered = new Set(shown.items.flatMap((i) => (i.kind === "conveyor" ? beltLinks(shown, i.id).map((l) => l.id) : [])));
  const chosenLink = p.editable && p.selected ? shown.links.find((l) => l.id === p.selected) : undefined;

  const around: Point[] = chosen && handles ? [...chosen.footprint, handles.turn, handles.size]
    : chosenLink && byId.has(chosenLink.from_item) && byId.has(chosenLink.to_item) ? linkPoints(chosenLink, byId.get(chosenLink.from_item)!, byId.get(chosenLink.to_item)!) : [];

  // Placed by hand after each render, from the bar's real size: it changes as its parts open and close.
  useLayoutEffect(() => {
    const el = barBox.current;
    if (!el) return;
    if (!around.length || moving) { el.style.visibility = "hidden"; return; }
    const on = around.map((q) => toPx(view, size, q)), xs = on.map((q) => q[0]), ys = on.map((q) => q[1]);
    const at = placeBar({ left: Math.min(...xs), top: Math.min(...ys) - DOT_R, right: Math.max(...xs), bottom: Math.max(...ys) + DOT_R },
      { w: el.offsetWidth, h: el.offsetHeight }, size);
    el.style.left = `${at.left}px`;
    el.style.top = `${at.top}px`;
    el.style.visibility = "visible";
  });

  const cell = Math.max(p.cell, p.grid);
  const text = LABEL * px;
  const rooms = nameRooms(shown.items.filter((i) => i.kind === "machine").map((i) => { const b = bounds(i.footprint); return { id: i.id, x: b.x, y: b.y, w: b.w, h: b.d }; }), text * 1.4);
  const label = (it: Item) => {
    if (p.selected === it.id || it.kind === "zone") return it.label;
    return shortName(it.label, Math.floor((rooms.get(it.id) ?? bounds(it.footprint).w * 1.5) / px / (LABEL * 0.6)) - 1);
  };

  // A belt's own wide target sits under the machines and conveyors, so a belt crossing a machine never takes its press.
  const beltTargets = (
    <g key="belts">
      {shown.links.map((l) => {
        const a = byId.get(l.from_item), b = byId.get(l.to_item);
        if (!a || !b || !p.editable || covered.has(l.id)) return null;
        return (
          <polyline key={l.id} points={linkPoints(l, a, b).map((q) => q.join(",")).join(" ")} fill="none" stroke="transparent" strokeWidth={24}
            vectorEffect="non-scaling-stroke" pointerEvents="stroke" data-belt={`${a.label} to ${b.label}`} role="button" tabIndex={0}
            aria-pressed={p.selected === l.id} aria-label={`Belt from ${a.label} to ${b.label}`} className="cursor-pointer focus-visible:outline-none"
            onFocus={() => p.onSelect(l.id)}
            onPointerDown={(e) => { if (e.button !== 0 || p.draw || p.connecting) return; e.stopPropagation(); settle(); p.onSelect(l.id); }} />
        );
      })}
    </g>
  );
  const byDepth = shown.items.slice().sort((a, b) => a.z - b.z);
  const floorFirst = byDepth.filter((i) => i.z < 0).length;
  const ordered = [...byDepth.slice(0, floorFirst), undefined, ...byDepth.slice(floorFirst)];

  return (
    <div ref={wrap} className="relative" onPointerEnter={() => { over.current = true; }} onPointerLeave={() => { over.current = false; }}>
      <svg ref={svg} viewBox={`${view.x} ${view.y} ${view.w} ${view.h}`} role="group" aria-label="Line layout drawing" data-testid="layout-canvas"
        tabIndex={-1} style={{ height: "calc(100dvh - 24rem)", minHeight: "24rem" }}
        className={`block w-full touch-none select-none rounded-lg border border-line bg-surface focus-visible:outline-2 focus-visible:outline-focus ${p.draw || p.connecting ? "cursor-crosshair" : "cursor-default"}`}
        onPointerDownCapture={onDownFirst} onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onCancel}>
        <defs>
          <pattern id="layout-grid" width={cell} height={cell} patternUnits="userSpaceOnUse">
            <path d={`M ${cell} 0 H 0 V ${cell}`} fill="none" className="stroke-line" vectorEffect="non-scaling-stroke" />
          </pattern>
          <marker id="layout-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M0 0 L10 5 L0 10 z" className="fill-ink" />
          </marker>
        </defs>
        {p.underlay && <UnderlayImage underlay={p.underlay} />}
        <rect x={0} y={0} width={shown.width_mm} height={shown.depth_mm} fill="url(#layout-grid)" className="stroke-line-strong" vectorEffect="non-scaling-stroke" />
        {ordered.map((it) => {
          if (it === undefined) return beltTargets;
          const b = bounds(it.footprint), on = p.selected === it.id || p.connecting === it.id;
          const points = it.footprint.map((q) => q.join(",")).join(" ");
          return (
            <g key={it.id} data-item={it.label || it.kind} data-kind={it.kind} data-x={Math.round(b.x)}
              tabIndex={p.editable ? 0 : undefined} role={p.editable ? "button" : "img"} aria-pressed={p.editable ? on : undefined}
              aria-label={`${it.kind} ${it.label}`.trim()} onFocus={() => p.editable && !p.draw && !p.connecting && p.onSelect(it.id)}
              onKeyDown={(e) => p.onKey(e, it.id)} onPointerDown={(e) => onItemDown(e, it)}
              className={`focus-visible:outline-none ${p.editable ? "cursor-move" : ""}`}>
              {p.editable && Math.min(b.w, b.d) / px < HIT_R * 2 && (
                <polygon points={points} fill="none" stroke="transparent" strokeWidth={24} vectorEffect="non-scaling-stroke" pointerEvents="stroke" />
              )}
              <polygon points={points} vectorEffect="non-scaling-stroke"
                className={`${FILL[it.kind]} ${p.flagged.has(it.id) ? "stroke-danger" : ""}`} strokeWidth={on ? 3 : p.flagged.has(it.id) ? 2.5 : 1}
                strokeDasharray={it.kind === "zone" ? "6 4" : undefined} />
            </g>
          );
        })}
        {shown.links.map((l) => {
          const a = byId.get(l.from_item), b = byId.get(l.to_item);
          if (!a || !b) return null;
          const on = p.selected === l.id;
          return (
            <polyline key={l.id} data-link points={linkPoints(l, a, b).map((q) => q.join(",")).join(" ")} fill="none" markerEnd="url(#layout-arrow)"
              className={`pointer-events-none ${on ? "stroke-focus" : "stroke-ink"}`} strokeWidth={on ? 3 : 1.5} vectorEffect="non-scaling-stroke"
              strokeDasharray={l.kind === "product" ? undefined : "4 4"} />
          );
        })}
        {/* Names are their own layer: a shortened one inside a button would not match what the button is called. */}
        <g aria-hidden="true" className="pointer-events-none">
          {byDepth.filter((it) => it.label && it.kind !== "wall" && it.kind !== "conveyor").map((it) => {
            const c = centre(it.footprint), b = bounds(it.footprint);
            // A zone's name sits at its top and a machine's under its box, clear of the belts that run between them.
            return (
              <text key={it.id} x={c[0]} y={it.kind === "zone" ? b.y + text * 1.2 : it.kind === "machine" ? b.y + b.d + text : c[1]}
                fontSize={text} textAnchor="middle" dominantBaseline="middle" strokeWidth={text / 4} paintOrder="stroke" className="fill-ink stroke-surface">{label(it)}</text>
            );
          })}
        </g>
        {chosen && handles && !p.connecting && (
          <g>
            <line x1={handles.top[0]} y1={handles.top[1]} x2={handles.turn[0]} y2={handles.turn[1]} className="stroke-focus" vectorEffect="non-scaling-stroke" />
            <line x1={handles.far[0]} y1={handles.far[1]} x2={handles.size[0]} y2={handles.size[1]} className="stroke-focus" vectorEffect="non-scaling-stroke" />
            <g data-handle="rotate" className="cursor-grab" onPointerDown={(e) => { if (e.button === 0) start(e, { kind: "rotate", id: chosen.id, from: floor(e) }); }}>
              <circle cx={handles.turn[0]} cy={handles.turn[1]} r={HIT_R * px} fill="transparent" />
              <circle cx={handles.turn[0]} cy={handles.turn[1]} r={DOT_R * px} className="fill-surface stroke-focus" strokeWidth={2} vectorEffect="non-scaling-stroke" />
            </g>
            <g data-handle="resize" className="cursor-nwse-resize" onPointerDown={(e) => {
              if (e.button !== 0) return;
              const at = floor(e);
              start(e, { kind: "resize", id: chosen.id, from: at, grab: [at[0] - handles.far[0], at[1] - handles.far[1]] });
            }}>
              <circle cx={handles.size[0]} cy={handles.size[1]} r={HIT_R * px} fill="transparent" />
              <rect x={handles.size[0] - DOT_R * px} y={handles.size[1] - DOT_R * px} width={DOT_R * 2 * px} height={DOT_R * 2 * px}
                className="fill-surface stroke-focus" strokeWidth={2} vectorEffect="non-scaling-stroke" />
            </g>
          </g>
        )}
      </svg>
      {p.bar && <div ref={barBox} style={{ maxWidth: Math.min(size.w - 8, 560) }} className="invisible absolute left-0 top-0 z-10 w-max">{p.bar}</div>}
      {p.children}
    </div>
  );
}
