"use client";
/**
 * The drawing as SVG, in millimetres. Brief 350: a press picks one item (Shift or Ctrl adds), a drag over empty floor
 * draws a box that picks what it touches, and dragging a picked item moves everything picked, snapping to the neighbours'
 * edges and middles (Alt turns that off). One picked item has handles to turn it and to size it from any side or corner.
 * Brief 351: a picked machine also has a dot on its sides to pull a belt from; a picked belt has its corners to drag; and
 * belts follow their machines while these are dragged.
 * Two fingers, Space or the middle button pan and zoom; one finger on the empty floor pans, unless "pick several" is on.
 * A drag is previewed here and becomes one undo step when the pointer is let go. The bar for what is picked (`bar`) is
 * placed over the drawing, beside it, or in one row under it on a narrow screen (`docked`).
 */
import {
  useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent as ReactPointerEvent, type ReactNode, type Ref,
} from "react";
import { UnderlayImage } from "@/features/layout-import/switch";
import type { Underlay } from "@/features/layout-import/types";
import { beltItems, beltOf, beltUnder, cornerHandles, dragCorner, followBelts, reroute } from "./belts";
import { groupBox, movable, pickBox, resizeSide, roomForHandles, shiftItems, turnItems, type Side } from "./arrange";
import { dragTo, type Box, type Dragged } from "./guides";
import { FILL, ItemName, ItemShape, type ItemHandlers } from "./items";
import { Ghosts, Layer, type Named, type Shapes } from "./layers";
import { addShape, beltLinks, bounds, centre, linkPoints, rotateTo, type ShapeKind } from "./logic";
import { BeltDots, CornerDots, GroupOutline, Guides, handlePlaces, Handles, PickBox, pullPlaces, SizeWords } from "./overlay";
import type { Drawing, Item, Point } from "./types";
import type { Unit } from "./units";
import { machineNames, mmPerPx, pinchView, placeBar, toMm, toPx, wheelAction, zoomAt, type Size, type View } from "./view";

/* Screen pixels. */
const HIT = 44, DOT_R = 8, LABEL = 13, SNAP = 8;

type Drag =
  | { kind: "move"; ids: string[]; set: ReadonlySet<string>; live: ReadonlySet<string>; hidden: ReadonlySet<string>; from: Point; start: Box; others: Box[]; only: string | null }
  | { kind: "pull"; id: string; from: Point }
  | { kind: "corner"; link: string; at: Point }
  | { kind: "rotate"; id: string; from: Point }
  | { kind: "resize"; id: string; side: Side; grab: Point }
  | { kind: "draw"; shape: ShapeKind; from: Point }
  | { kind: "box"; from: Point; base: string[]; tap: string[] | null }
  | { kind: "pan"; from: Point; view: View; tap: string[] | null };

type Preview =
  | ({ kind: "move"; ids: ReadonlySet<string>; live: ReadonlySet<string>; hidden: ReadonlySet<string> } & Dragged)
  | { kind: "pull"; from: Point; to: Point; over: string | null }
  | { kind: "shape"; drawing: Drawing; size: string | null }
  | { kind: "box"; from: Point; to: Point };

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
  grid: number;
  cell: number;
  unit: Unit;
  /** The picked items, or one picked link. */
  selected: readonly string[];
  /** A press adds and takes away instead of picking one (for fingers and the keyboard). */
  several: boolean;
  flagged: ReadonlySet<string>;
  /** Each machine's shape from above, by machine. */
  shapes: Shapes;
  editable: boolean;
  newId: () => string;
  onSelect: (ids: string[]) => void;
  /** A belt was pulled from one machine to another. */
  onPull: (from: string, to: string) => void;
  /** `moved` names the items a drag moved. */
  onCommit: (next: Drawing, moved?: readonly string[]) => void;
  onKey: (e: KeyboardEvent, id: string) => void;
  underlay?: Underlay | null;
  /** Controls for what is picked. */
  bar?: ReactNode;
  docked?: boolean;
  /** While something is dragged or sized: the items as they would be let go; null when let go (brief 353). */
  onLive?: (moving: readonly Item[] | null) => void;
  /** Laid over the drawing (the ways to start an empty floor). */
  children?: ReactNode;
}

export function Canvas({ ref: handle, drawing, selected, ...p }: Props) {
  const svg = useRef<SVGSVGElement>(null);
  const wrap = useRef<HTMLDivElement>(null);
  const barBox = useRef<HTMLDivElement>(null);
  const drag = useRef<Drag | null>(null);
  const press = useRef<[number, number] | null>(null);   // where the pointer went down, until it has really moved
  const fingers = useRef(new Map<number, Point>());
  const pinch = useRef<{ view: View; from: [Point, Point] } | null>(null);
  const space = useRef(false);
  const over = useRef(false);
  const pointing = useRef(false);   // focus that comes from a press is not a pick of its own
  const [preview, setPreview] = useState<Preview | null>(null);
  const [size, setSize] = useState<Size>({ w: 900, h: 500 });
  const [shiftHeld, setShiftHeld] = useState(false);
  const { view, onView } = p;
  const px = mmPerPx(view, size);   // millimetres in one screen pixel
  const moving = preview?.kind === "move" && (preview.dx || preview.dy) ? preview : null;   // a plain press moves nothing
  /** The floor as painted: sizing, turning and drawing change it; a move leaves it be and is drawn above it. */
  const base = preview?.kind === "shape" ? preview.drawing : drawing;
  /** The drawing as it would be let go now. */
  const shown = useMemo(
    () => (preview?.kind === "move" ? reroute(shiftItems(drawing, [...preview.ids], preview.dx, preview.dy), preview.live) : preview?.kind === "shape" ? preview.drawing : drawing),
    [preview, drawing]);
  const carried = useMemo(() => beltItems(drawing), [drawing]);
  const { onLive } = p;
  useEffect(() => {
    if (!onLive) return;
    const was = new Set(drawing.items);
    onLive(preview && preview.kind !== "box" && preview.kind !== "pull" ? shown.items.filter((i) => !was.has(i)) : null);
  }, [preview, shown, drawing, onLive]);
  const items = base.items;
  const movedIds = moving?.hidden;
  const picked = useMemo(() => new Set(selected), [selected]);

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

  // While Shift is held the floating bar steps aside, so it never takes the press meant for the item under it.
  useEffect(() => {
    const set = (e: globalThis.KeyboardEvent) => { if (e.key === "Shift") setShiftHeld(e.type === "keydown"); };
    const gone = () => setShiftHeld(false);
    window.addEventListener("keydown", set);
    window.addEventListener("keyup", set);
    window.addEventListener("blur", gone);
    return () => { window.removeEventListener("keydown", set); window.removeEventListener("keyup", set); window.removeEventListener("blur", gone); };
  }, []);

  // Space held pans with any drag, as in drawing programs. It must not scroll the page meanwhile.
  // Alt turns guides off during a drag, and must not also open the browser's menu.
  useEffect(() => {
    const down = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Alt" && drag.current) return e.preventDefault();
      const t = e.target as Element;
      if (e.code !== "Space" || t.closest?.("input, textarea, select, button, a, [role=dialog]")) return;
      if (!wrap.current?.contains(t) && !(over.current && t === document.body)) return;
      space.current = true;
      e.preventDefault();
    };
    const up = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Alt" && drag.current) e.preventDefault();
      if (e.code === "Space") space.current = false;
    };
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
  const pan = (e: ReactPointerEvent, tap: string[] | null) => start(e, { kind: "pan", from: [e.clientX, e.clientY], view, tap });
  const drop = () => { drag.current = null; press.current = null; setPreview(null); };
  const released = () => setTimeout(() => { pointing.current = false; });

  /** A drag on empty floor: a box with a mouse or a pen; a finger looks around unless "pick several" is on. */
  const onFloorDrag = (e: ReactPointerEvent, tap: string[] | null) => {
    if (!p.editable || (e.pointerType === "touch" && !p.several)) return pan(e, tap);
    const base = e.shiftKey || e.ctrlKey || e.metaKey || p.several ? [...selected] : [];
    start(e, { kind: "box", from: floor(e), base, tap });
  };

  /** A value still being typed in a panel is committed before the selection changes under it. */
  const settle = () => (document.activeElement as HTMLElement | null)?.closest?.("input")?.blur();

  /** A click is not a drag: within a few pixels nothing moves, so picking an off-grid item never snaps it. */
  const still = (e: ReactPointerEvent) => !!press.current && Math.hypot(e.clientX - press.current[0], e.clientY - press.current[1]) < (e.pointerType === "touch" ? 8 : 3);

  /** Before any item sees the press: a second finger starts a pinch, Space or the middle button pans. */
  const onDownFirst = (e: ReactPointerEvent) => {
    pointing.current = true;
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
    if (e.button === 1 || (e.button === 0 && space.current)) { e.preventDefault(); pan(e, null); }
  };

  const onDown = (e: ReactPointerEvent) => {
    if (e.button !== 0) return;
    settle();
    if (p.editable && p.draw) return start(e, { kind: "draw", shape: p.draw, from: floor(e) });
    onFloorDrag(e, p.several || e.shiftKey ? null : []);
  };

  const onItemDown = (e: ReactPointerEvent, it: Item) => {
    if (!p.editable || e.button !== 0 || p.draw) return;
    settle();
    const adding = e.shiftKey || e.ctrlKey || e.metaKey || p.several;
    const has = picked.has(it.id);
    const ids = selected.filter((id) => drawing.items.some((i) => i.id === id));
    let next = ids;
    if (adding) {
      next = has ? ids.filter((id) => id !== it.id) : [...ids, it.id];
      p.onSelect(next);
      if (has) return e.stopPropagation();
    } else if (!has) {
      // A zone covers much of the floor, and a locked item stays put: until picked, a drag on a zone is a drag on the floor.
      if (it.kind === "zone" || it.locked) return onFloorDrag(e, [it.id]);
      next = [it.id];
      p.onSelect(next);
    }
    if (it.locked) return onFloorDrag(e, adding ? null : [it.id]);
    // A belt follows its machines: it goes along only when both of them do, and is never dragged by itself.
    const asked = new Set(movable(drawing, next).filter((id) => !carried.has(id)));
    const belts = drawing.links.filter((l) => l.belt && (asked.has(l.from_item) || asked.has(l.to_item)));
    for (const l of belts) if (asked.has(l.from_item) && asked.has(l.to_item)) asked.add(l.belt!.item_id);
    const who = [...asked], box = groupBox(drawing, who);
    if (!box) return onFloorDrag(e, adding ? null : [it.id]);
    const moved = new Set(who);
    const live = belts.filter((l) => !moved.has(l.belt!.item_id));
    const others = drawing.items.filter((i) => !moved.has(i.id) && i.kind !== "zone" && i.kind !== "label").map((i) => bounds(i.footprint));
    start(e, {
      kind: "move", ids: who, set: moved, live: new Set(live.map((l) => l.id)), hidden: new Set([...who, ...live.map((l) => l.belt!.item_id)]),
      from: floor(e), start: box, others, only: !adding && has && ids.length > 1 ? it.id : null,
    });
  };

  const look = (d: Drag, at: Point, guides: boolean): Preview | null => {
    if (d.kind === "pan") return null;
    if (d.kind === "box") return { kind: "box", from: d.from, to: at };
    if (d.kind === "move") {
      const to = dragTo(d.start, d.others, at[0] - d.from[0], at[1] - d.from[1],
        { grid: p.grid, within: SNAP * px, guides, floor: { w: drawing.width_mm, d: drawing.depth_mm } });
      return { kind: "move", ids: d.set, live: d.live, hidden: d.hidden, ...to };
    }
    if (d.kind === "pull") {
      // A little slack, so the end does not have to be exact.
      const slack = 12 * px, over = drawing.items.find((i) => {
        const b = bounds(i.footprint);
        return i.kind === "machine" && i.id !== d.id && at[0] >= b.x - slack && at[0] <= b.x + b.w + slack && at[1] >= b.y - slack && at[1] <= b.y + b.d + slack;
      });
      return { kind: "pull", from: d.from, to: at, over: over?.id ?? null };
    }
    if (d.kind === "corner") return { kind: "shape", drawing: dragCorner(drawing, d.link, d.at, at, p.grid), size: null };
    if (d.kind === "draw") return { kind: "shape", drawing: addShape(drawing, "preview", d.shape, d.from, at, p.grid), size: "preview" };
    if (d.kind === "resize") return { kind: "shape", drawing: followBelts(drawing, resizeSide(drawing, d.id, d.side, [at[0] - d.grab[0], at[1] - d.grab[1]], p.grid)), size: d.id };
    // The handle's own arithmetic gives the angle; turning through the group's way keeps it on the floor.
    const turned = rotateTo(drawing, d.id, d.from, at, p.grid).items.find((i) => i.id === d.id)!;
    const was = drawing.items.find((i) => i.id === d.id)!;
    return { kind: "shape", drawing: followBelts(drawing, turnItems(drawing, [d.id], turned.rotation_deg - was.rotation_deg)), size: null };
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
    setPreview(look(d, floor(e), !e.altKey));
  };

  const onUp = (e: ReactPointerEvent) => {
    released();
    fingers.current.delete(e.pointerId);
    if (pinch.current) { if (fingers.current.size < 2) pinch.current = null; return; }
    const d = drag.current, tap = still(e);
    drop();
    if (!d) return;
    // A press on a dot that goes nowhere is a press on what lies under it (a dot can sit on the next belt).
    if (tap && d.kind === "pull") {
      const [x, y] = floor(e);
      const under = drawing.items.filter((i) => i.id !== d.id && i.kind !== "zone").reverse().find((i) => {
        const b = bounds(i.footprint);
        return x >= b.x && x <= b.x + b.w && y >= b.y && y <= b.y + b.d;
      });
      if (under) p.onSelect([under.id]);
      return;
    }
    if (d.kind === "pan") { if (tap && d.tap) p.onSelect(d.tap); return; }
    if (tap) {
      if (d.kind === "box" && d.tap) p.onSelect(d.tap);
      if (d.kind === "move" && d.only) p.onSelect([d.only]);
      return;
    }
    if (d.kind === "box") return p.onSelect([...new Set([...d.base, ...pickBox(drawing, d.from, floor(e))])]);
    const done = look(d, floor(e), !e.altKey);
    if (done?.kind === "move") {
      const next = shiftItems(drawing, [...done.ids], done.dx, done.dy);
      if (next !== drawing) p.onCommit(next, [...done.ids]);
      return;
    }
    if (done?.kind === "pull") { if (done.over && d.kind === "pull") p.onPull(d.id, done.over); return; }
    if (done?.kind !== "shape" || done.drawing === drawing) return;
    if (d.kind !== "draw") return p.onCommit(done.drawing);
    const id = p.newId();
    p.onCommit({ ...done.drawing, items: done.drawing.items.map((i) => (i.id === "preview" ? { ...i, id } : i)) });
    p.onSelect([id]);
  };

  const onCancel = (e: ReactPointerEvent) => {
    released();
    fingers.current.delete(e.pointerId);
    if (fingers.current.size < 2) pinch.current = null;
    drop();
  };

  // The items are memoised: they reach the latest handlers through this.
  const handlers = useRef<ItemHandlers>({ down: () => {}, focus: () => {}, key: () => {} });
  useLayoutEffect(() => {
    handlers.current = {
      down: onItemDown,
      // Tabbing to an item picks it, except while several are being picked.
      focus: (it) => { if (p.editable && !p.draw && !p.several && !pointing.current && !picked.has(it.id)) p.onSelect([it.id]); },
      key: p.onKey,
    };
  });

  const byId = new Map(shown.items.map((i) => [i.id, i]));
  const chosen = p.editable && !p.draw ? shown.items.filter((i) => picked.has(i.id)) : [];
  const alone = chosen.length === 1 && !p.several ? chosen[0] : undefined;
  const beltLink = alone && carried.has(alone.id) ? beltOf(shown, alone.id) : undefined;
  const single = alone && !alone.locked && !beltLink ? alone : undefined;
  const puller = alone?.kind === "machine" && !alone.locked ? alone : undefined;
  /** The belt a lone machine being dragged would join. */
  const under = moving && moving.ids.size === 1 ? (() => {
    const it = shown.items.find((i) => moving.ids.has(i.id));
    return it?.kind === "machine" ? beltUnder(drawing, bounds(it.footprint), it.id) : undefined;
  })() : undefined;
  // Belts that no conveyor draws are picked by their own line.
  const covered = useMemo(() => new Set(drawing.items.flatMap((i) => (i.kind === "conveyor" ? beltLinks(drawing, i.id).map((l) => l.id) : []))), [drawing]);
  const chosenLink = p.editable ? shown.links.find((l) => picked.has(l.id)) : undefined;

  const around: Point[] = chosen.length ? [...chosen.flatMap((i) => i.footprint), ...(single && roomForHandles(single.footprint, px) ? handlePlaces(single, px) : []), ...(puller && roomForHandles(puller.footprint, px) ? pullPlaces(puller, px) : []), ...(beltLink ? cornerHandles(beltLink) : [])]
    : chosenLink && byId.has(chosenLink.from_item) && byId.has(chosenLink.to_item) ? linkPoints(chosenLink, byId.get(chosenLink.from_item)!, byId.get(chosenLink.to_item)!) : [];

  // Placed by hand after each render, from the bar's real size: it changes as its parts open and close.
  useLayoutEffect(() => {
    const el = barBox.current;
    if (!el || p.docked) return;
    if (!around.length || preview) { el.style.visibility = "hidden"; return; }
    const on = around.map((q) => toPx(view, size, q)), xs = on.map((q) => q[0]), ys = on.map((q) => q[1]);
    const at = placeBar({ left: Math.min(...xs), top: Math.min(...ys) - DOT_R, right: Math.max(...xs), bottom: Math.max(...ys) + DOT_R },
      { w: el.offsetWidth, h: el.offsetHeight }, size);
    el.style.left = `${at.left}px`;
    el.style.top = `${at.top}px`;
    el.style.visibility = "visible";
  });

  const cell = Math.max(p.cell, p.grid);
  const text = LABEL * px;
  const names = useMemo(() => machineNames(
    drawing.items.filter((i) => i.kind === "machine").map((i) => { const b = bounds(i.footprint); return { id: i.id, name: i.label, x: b.x, y: b.y, w: b.w, h: b.d }; }),
    text * 0.6, text * 1.4), [drawing, text]);

  // The items and names are built only when they change, not on each step of a drag: what moves is shifted below.
  const byDepth = useMemo(() => items.slice().sort((a, b) => a.z - b.z), [items]);
  const flagged = p.flagged, target = preview?.kind === "pull" ? preview.over : null, editable = p.editable, shapes = p.shapes;
  const [underBelts, overBelts] = useMemo(() => {
    const shape = (it: Item) => {
      const b = bounds(it.footprint);
      return (
        <ItemShape key={it.id} item={it} on={picked.has(it.id) || target === it.id} fixed={carried.has(it.id)} flagged={flagged.has(it.id)} editable={editable}
          small={editable && Math.min(b.w, b.d) / px < HIT} moved={!!movedIds?.has(it.id)} handlers={handlers}
          shape={(it.machine_id && shapes.get(it.machine_id)) || null} px={px} />
      );
    };
    return [byDepth.filter((i) => i.z < 0).map(shape), byDepth.filter((i) => i.z >= 0).map(shape)];
  }, [byDepth, picked, target, carried, flagged, editable, px, movedIds, shapes]);
  const named: Named[] = useMemo(() => byDepth.flatMap((it) => {
    if (!it.label || it.kind === "wall" || it.kind === "conveyor") return [];
    const name = names.get(it.id);
    const say = picked.has(it.id) || it.kind !== "machine" ? it.label : name?.text;
    if (!say) return [];
    const c = centre(it.footprint), b = bounds(it.footprint);
    // A zone's name sits at its top and a machine's under its box, clear of the belts that run between them.
    const y = it.kind === "zone" ? b.y + text * 1.2 : it.kind !== "machine" ? c[1] : name?.over && !picked.has(it.id) ? b.y - text : b.y + b.d + text;
    return [{ id: it.id, x: c[0], y, text: say }];
  }), [byDepth, names, picked, text]);
  const words = useMemo(() => named.map((n) => <ItemName key={n.id} x={n.x} y={n.y} size={text} text={n.text} moved={!!movedIds?.has(n.id)} />), [named, text, movedIds]);
  const shiftedIds = moving?.ids;
  const ghosts = useMemo(() => shiftedIds && { items: byDepth.filter((i) => shiftedIds.has(i.id)), names: named.filter((n) => shiftedIds.has(n.id)) }, [byDepth, named, shiftedIds]);
  // Hidden on the floor while their picture moves above it.
  useLayoutEffect(() => {
    const moved = svg.current?.querySelectorAll("[data-moved]");
    moved?.forEach((el) => el.setAttribute("visibility", "hidden"));
    return () => moved?.forEach((el) => el.removeAttribute("visibility"));
  }, [movedIds]);
  const line = (l: Drawing["links"][number], of: Map<string, Item>, moved: boolean) => {
    const a = of.get(l.from_item), b = of.get(l.to_item);
    if (!a || !b) return null;
    const on = picked.has(l.id);
    return (
      <polyline key={l.id} data-link={moved ? undefined : true} data-moved={(!moved && (movedIds?.has(l.from_item) || movedIds?.has(l.to_item))) || undefined}
        points={linkPoints(l, a, b).map((q) => q.join(",")).join(" ")} fill="none" markerEnd="url(#layout-arrow)"
        className={`pointer-events-none ${on ? "stroke-focus" : "stroke-ink"}`} strokeWidth={on ? 3 : 1.5} vectorEffect="non-scaling-stroke"
        strokeDasharray={l.kind === "product" ? undefined : "4 4"} />
    );
  };
  const onFloor = preview?.kind === "move" ? new Map(drawing.items.map((i) => [i.id, i])) : byId;
  const floorLinks = preview?.kind === "move" ? drawing.links : shown.links;
  // A belt's own wide target sits under the machines and conveyors, so a belt crossing a machine never takes its press.
  const beltTargets = (
    <g key="belts">
      {floorLinks.map((l) => {
        const a = onFloor.get(l.from_item), b = onFloor.get(l.to_item);
        if (!a || !b || !p.editable || covered.has(l.id)) return null;
        return (
          <polyline key={l.id} points={linkPoints(l, a, b).map((q) => q.join(",")).join(" ")} fill="none" stroke="transparent" strokeWidth={24}
            vectorEffect="non-scaling-stroke" pointerEvents="stroke" data-belt={`${a.label} to ${b.label}`} role="button" tabIndex={0}
            aria-pressed={picked.has(l.id)} aria-label={`Belt from ${a.label} to ${b.label}`} className="cursor-pointer focus-visible:outline-none"
            onFocus={() => p.onSelect([l.id])}
            onPointerDown={(e) => { if (e.button !== 0 || p.draw) return; e.stopPropagation(); settle(); p.onSelect([l.id]); }} />
        );
      })}
    </g>
  );
  const sized = preview?.kind === "shape" && preview.size ? preview.drawing.items.find((i) => i.id === preview.size) : undefined;

  return (
    <div ref={wrap} className="space-y-2" onPointerEnter={() => { over.current = true; }} onPointerLeave={() => { over.current = false; }}>
      <div className={`relative ${moving ? "overflow-hidden" : ""}`}>
        <svg ref={svg} viewBox={`${view.x} ${view.y} ${view.w} ${view.h}`} role="group" aria-label="Line layout drawing" data-testid="layout-canvas" data-drawing
          tabIndex={-1} style={{ height: "calc(100dvh - 24rem)", minHeight: "24rem" }}
          className={`block w-full touch-none select-none rounded-lg border border-line bg-surface focus-visible:outline-2 focus-visible:outline-focus ${p.draw || preview?.kind === "pull" ? "cursor-crosshair" : "cursor-default"}`}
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
          <rect x={0} y={0} width={base.width_mm} height={base.depth_mm} fill="url(#layout-grid)" className="stroke-line-strong" vectorEffect="non-scaling-stroke" />
          {underBelts}
          {beltTargets}
          {overBelts}
          {floorLinks.map((l) => line(l, onFloor, false))}
          {/* Names are their own layer: a shortened one inside a button would not match what the button is called. */}
          <g aria-hidden="true" className="pointer-events-none">
            {words}
          </g>
          {chosen.length > 1 && !moving && <GroupOutline items={chosen} />}
          {single && !moving && roomForHandles(single.footprint, px) && (
            <Handles item={single} px={px}
              onTurn={(e) => start(e, { kind: "rotate", id: single.id, from: floor(e) })}
              onSize={(e, side, edge) => { const at = floor(e); start(e, { kind: "resize", id: single.id, side, grab: [at[0] - edge[0], at[1] - edge[1]] }); }} />
          )}
          {puller && !moving && preview?.kind !== "shape" && roomForHandles(puller.footprint, px) && (
            <BeltDots item={puller} px={px} onPull={(e, from) => start(e, { kind: "pull", id: puller.id, from })} />
          )}
          {beltLink && !moving && !alone!.locked && (
            <CornerDots at={cornerHandles(beltLink)} px={px} onDrag={(e, at) => start(e, { kind: "corner", link: beltLink.id, at })} />
          )}
          {preview?.kind === "pull" && (
            <line data-pull x1={preview.from[0]} y1={preview.from[1]} x2={preview.to[0]} y2={preview.to[1]} pointerEvents="none"
              className="stroke-accent-strong" strokeWidth={4} strokeDasharray="8 6" vectorEffect="non-scaling-stroke" />
          )}
          {sized && <SizeWords item={sized} px={px} unit={p.unit} />}
          {preview?.kind === "box" && <PickBox from={preview.from} to={preview.to} />}
        </svg>
        {moving && ghosts && (
          <>
            <Layer name="moved" view={view} shift={[moving.dx / px, moving.dy / px]}>
              <Ghosts items={ghosts.items} names={ghosts.names} size={text} px={px} shapes={shapes} />
            </Layer>
            <Layer name="guides" view={view}>
              {under && <polyline data-join points={under.path.map((q) => q.join(",")).join(" ")} fill="none" className="stroke-accent-strong" strokeOpacity={0.6} strokeWidth={14} vectorEffect="non-scaling-stroke" />}
              {shown.items.filter((i) => moving.hidden.has(i.id) && !moving.ids.has(i.id)).map((i) => (
                <polygon key={i.id} data-rerouted points={i.footprint.map((q) => q.join(",")).join(" ")} className={FILL.conveyor} vectorEffect="non-scaling-stroke" />
              ))}
              {shown.links.filter((l) => moving.ids.has(l.from_item) || moving.ids.has(l.to_item)).map((l) => line(l, byId, true))}
              {chosen.length > 1 && <GroupOutline items={chosen} />}
              <Guides lines={moving.lines} gaps={moving.gaps} px={px} unit={p.unit} />
            </Layer>
          </>
        )}
        {p.bar && !p.docked && (
          <div ref={barBox} style={{ maxWidth: Math.min(size.w - 8, 640) }} className={`invisible absolute left-0 top-0 z-10 w-max select-none ${shiftHeld ? "pointer-events-none opacity-25" : ""}`}>{p.bar}</div>
        )}
        {p.children}
      </div>
      {p.docked && <div className="min-h-12" data-dock>{p.bar}</div>}
    </div>
  );
}
