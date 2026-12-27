"use client";
/** The line in 3D (brief 312). The scene is a canvas; the labels are HTML on top, so they are read, reached by keyboard
 *  and tapped. Only the machines and areas that matter are labelled, no label covers another, and the camera flies to the
 *  area or machine chosen (at once with reduced motion) (brief 340). The look is light, dark or high contrast (a floor
 *  TV), and the walls of the floor plan behind the layout stand in the picture (brief 339). */
import { useCallback, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState, type ReactNode, type Ref } from "react";
import { Button, cx, Select } from "@/components/ui/primitives";
import { getBackground } from "../layout-import/api";
import { arrange } from "../line-map/arrange";
import { PRIORITY } from "../line-map/focus";
import { ease, machineItems } from "../line-map/geometry";
import { AreaWords, MachineWords } from "../line-map/label-body";
import type { PictureProps } from "../line-map/line-view";
import { machineSentence } from "../line-map/machine-box";
import { statusOf } from "../line-map/state";
import type { Layout } from "../line-map/types";
import type { LiveMachine } from "../live/types";
import { MarkChips } from "../map-overlays/controls";
import type { Marks } from "../map-overlays/types";
import { getMachineModels } from "./models";
import { fitLine, frameMax } from "./fit";
import { blocks, projectPoint, tween, type Pose, type ViewName } from "./scene";
import { createStage, type Moving, type Spot, type Stage } from "./stage";
import { isLook, lookOf, planSurrounds, type LookName, type Surround } from "./surroundings";

const LOOK_KEY = "racklore.line3d.look";
/** Read in the browser only: this component is never rendered on the server. */
function firstLook(): LookName {
  let saved: string | null = null;
  try { saved = window.localStorage.getItem(LOOK_KEY); } catch { /* storage is off */ }
  return lookOf(new URLSearchParams(window.location.search).get("look"), saved, window.matchMedia("(prefers-color-scheme: dark)").matches);
}

const VIEWS: [ViewName, string][] = [["orbit", "Orbit view"], ["top", "Top view"], ["walk", "Walk height"]];
const WALK: [string, string][] = [["ArrowLeft", "Turn left"], ["ArrowUp", "Step forward"], ["ArrowDown", "Step back"], ["ArrowRight", "Turn right"]];
const FLIGHT_MS = 900;
/** Frames further apart than this while the view keeps moving mean a slow device, where moving the labels costs more
 *  than the picture (brief 318). They are then put away, never left pointing at the wrong machine, and come back placed
 *  as soon as the view rests. */
const SLOW_MS = 25;
const REST_MS = 150;
/** A label only ever moves up: below its spot it would cover the machine it names (brief 342). One with no room is left
 *  out, and the list has it. */
const ABOVE_ONLY = [0, -1, -2, -3, -4];
const LABEL = "invisible absolute left-0 top-0 w-max will-change-transform";

/** A camera a person saved, or the floor TV chose (brief 342). */
export type Shot = Pose & { view: ViewName };
/** A view's kind alone: that view's own camera over the line. */
export type ShotOrKind = Shot | { view: ViewName };
export interface ViewHandle { shot: () => Shot | null; show: (shot: Shot) => void }

export function Line3D({ lineId, layout, machines, constraintId, marks, moving, light, startedAt, onFail, labels, areaLabels, focus, selected, minutes, onSelect, onArea, tools, ref, shot, fill }: PictureProps & {
  /** More controls beside the view buttons: saved views. */
  tools?: ReactNode;
  /** Where the camera is, and a way to send it somewhere. */
  ref?: Ref<ViewHandle>;
  /** The floor TV: show this camera, and fill the screen. */
  shot?: ShotOrKind | null; fill?: boolean;
  lineId: string; layout: Layout; marks?: Marks;
  /** Product on the belts (brief 341). */
  moving: Moving | null; machines: ReadonlyArray<LiveMachine>; constraintId: string | null;
  /** A weak device that asked for 3D anyway. */
  light: boolean;
  /** performance.now() when the layout arrived: the first drawing reports how long it took (data-draw-ms). */
  startedAt?: number;
  onFail: () => void;
}) {
  const region = useRef<HTMLDivElement>(null);
  // The frame is as tall as the line needs at this width (brief 342).
  const [tall, setTall] = useState<number | null>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const watch = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)));
    watch.observe(region.current!);
    return () => watch.disconnect();
  }, []);
  const host = useRef<HTMLDivElement>(null);
  const words = useRef<HTMLDivElement>(null);
  const stage = useRef<Stage | null>(null);
  // Label sizes, measured once a render: reading them on every frame makes the browser lay the page out again.
  const sizes = useRef(new Map<string, { w: number; h: number }>());
  const room = useRef<{ width: number; height: number } | null>(null);
  useEffect(() => {
    // A new size of the picture (the window turned or resized): measure everything again at the next drawing.
    const watch = new ResizeObserver(() => { room.current = null; sizes.current.clear(); });
    watch.observe(host.current!);
    return () => watch.disconnect();
  }, []);
  const seen = useRef<{ spots: ReadonlyMap<string, Spot>; camera: Pose } | null>(null);
  const [ready, setReady] = useState(0);
  const [view, setView] = useState<ViewName>("orbit");
  const [look, setLook] = useState<LookName>(firstLook);
  const [planMissing, setPlanMissing] = useState(false);
  const choose = (next: LookName) => {
    setLook(next);
    try { window.localStorage.setItem(LOOK_KEY, next); } catch { /* storage is off */ }
  };
  const press = useRef<{ x: number; y: number } | null>(null);
  const flight = useRef(0);
  const fail = useRef(onFail);
  useEffect(() => { fail.current = onFail; });

  const drawn = machineItems(layout);
  const ids = drawn.map((i) => i.machine_id!);
  // Polls return a new object each time; the scene is rebuilt only when the drawing itself changes.
  const drawing = `${layout.version}:${layout.published_at}:${ids.join()}:${look}`;
  const latest = useRef({ layout, ids, startedAt, light, look, lineId });
  useEffect(() => { latest.current = { layout, ids, startedAt, light, look, lineId }; });

  useEffect(() => {
    if (!width || fill) return;
    setTall(fitLine(blocks(latest.current.layout), width, frameMax(), view === "top" ? "top" : "orbit").height);
  }, [width, view, drawing, fill]);

  // Where each area's name hangs: at the left edge of its machines on screen, so it covers none of them.
  const hooks = useRef(new Map<string, [number, number, number][]>());
  const hang = () => {
    const all = blocks(layout);
    hooks.current = new Map(areaLabels.flatMap((a) => {
      const own = all.filter((b) => b.machineId && a.machineIds.includes(b.machineId));
      if (!own.length) return [];
      const xs = own.flatMap((b) => b.ring.map((point) => point[0])), zs = own.flatMap((b) => b.ring.map((point) => point[1]));
      const x = [Math.min(...xs), Math.max(...xs)], z = [Math.min(...zs), Math.max(...zs)];
      return [[a.id, x.flatMap((px) => z.map((pz): [number, number, number] => [px, 0, pz]))] as const];
    }));
  };

  const place = useCallback(() => {
    const el = words.current, frame = seen.current;
    if (!el || !frame) return;
    const size = room.current ?? (room.current = { width: el.clientWidth, height: el.clientHeight });
    arrange(el, (key) => {
      const id = key.slice(2);
      if (key.startsWith("m:")) {
        const spot = frame.spots.get(id);
        return spot?.inView ? { x: spot.x, y: spot.y } : null;
      }
      const corners = hooks.current.get(id)?.map((c) => projectPoint(frame.camera, size, c));
      const at = corners && {
        x: Math.min(...corners.map((c) => c.x)), y: corners.reduce((sum, c) => sum + c.y, 0) / corners.length,
        ahead: corners.every((c) => c.ahead),
      };
      // a wide row starts outside the picture: its name stays at the picture's edge
      return at?.ahead && at.y > 0 && at.y < size.height && Math.abs(at.x - size.width / 2) < size.width ? { x: Math.min(size.width, Math.max(0, at.x)), y: at.y, centred: true } : null;
    }, sizes.current, size, ABOVE_ONLY);
  }, []);
  // A render can change a label's words or which labels there are: measure and place again.
  useLayoutEffect(() => { sizes.current.clear(); room.current = null; hang(); place(); });

  const pace = useRef<{ last: number; slow: number; rest?: ReturnType<typeof setTimeout> }>({ last: 0, slow: 0 });
  useEffect(() => () => clearTimeout(pace.current.rest), []);

  const onFrame = useCallback((spots: ReadonlyMap<string, Spot>, camera: Pose, calls: number) => {
    const el = region.current!;
    seen.current = { spots, camera };
    const own = pace.current;
    const now = performance.now(), gap = now - own.last;
    own.last = now;
    own.slow = gap > SLOW_MS && gap < 200 ? own.slow + 1 : 0;
    clearTimeout(own.rest);
    // Written only when it changes: one style on the layer, not one on every label.
    const show = (opacity: "" | "0") => { if (words.current && words.current.style.opacity !== opacity) words.current.style.opacity = opacity; };
    const settle = () => { place(); show(""); };
    if (own.slow < 2) settle();
    else {
      show("0");
      own.rest = setTimeout(settle, REST_MS);
    }
    for (const label of words.current?.querySelectorAll<HTMLElement>("[data-machine]") ?? []) {
      const spot = spots.get(label.dataset.machine!);
      if (spot) label.dataset.at = `${Math.round(spot.bodyX)},${Math.round(spot.bodyY)}`;
    }
    el.dataset.camera = camera.position.map((v) => v.toFixed(1)).join(",");
    el.dataset.frames = String(Number(el.dataset.frames ?? 0) + 1);
    el.dataset.drawCalls = String(calls);
    const { startedAt: from } = latest.current;
    if (from != null && !el.dataset.drawMs) el.dataset.drawMs = String(Math.round(performance.now() - from));
  }, [place]);

  useEffect(() => {
    let gone = false;
    let made: Stage | null = null;
    (async () => {
      const { layout: drawnLayout, lineId: line, light: weak, look: chosen } = latest.current;
      const behind = weak ? null : drawnLayout.background;
      // Without the plan drawing the line is still shown; the page says its walls are missing.
      let lost = false;
      const [models, svg] = await Promise.all([
        getMachineModels(latest.current.ids),
        behind ? getBackground(line, behind.document_id).catch(() => { lost = true; return null; }) : null,
      ]);
      if (gone) return;
      setPlanMissing(lost);
      const plan: Surround[] = behind && svg ? planSurrounds(svg, behind) : [];
      made = await createStage(host.current!, { layout: drawnLayout, models, light: weak, look: chosen, plan, onFrame, onLost: () => fail.current() });
      if (gone) return made.dispose();
      stage.current = made;
      region.current!.dataset.models = String(models.size);
      setReady((n) => n + 1);
    })().catch(() => { if (!gone) fail.current(); });
    return () => { gone = true; stage.current = null; made?.dispose(); };
  }, [drawing, onFrame]);

  const byMachine = new Map(machines.map((m) => [m.id, m]));
  useEffect(() => {
    stage.current?.update(machines, new Map(machines.map((m) => [m.id, statusOf(m).state])), constraintId);
  }, [ready, machines, constraintId]);

  useEffect(() => { stage.current?.flow(moving); }, [ready, moving]);

  // Fly to what is chosen, or back to the whole line in the chosen view.
  const stop = () => cancelAnimationFrame(flight.current);
  const focusKey = focus?.join() ?? "";
  useEffect(() => { stage.current?.lookAt(focusKey ? focusKey.split(",") : []); }, [ready, focusKey]);
  const was = useRef({ ready: 0, view: "orbit" as ViewName, focusKey: "" });
  useEffect(() => {
    const at = stage.current, el = host.current;
    if (!at || !el) return;
    const before = was.current;
    was.current = { ready, view, focusKey };
    const flying = before.ready === ready && before.focusKey !== focusKey && !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const part = focusKey ? focusKey.split(",") : [];
    const to = at.fitting(part);
    stop();
    if (!part.length && shot) return;
    const land = () => (part.length ? at.goTo(at.fitting(part)) : at.setView(view));
    if (!flying) return land();
    const from = at.pose();
    let start = 0;
    const step = (now: number) => {
      start ||= now;
      const t = (now - start) / FLIGHT_MS;
      if (t >= 1) return land();
      at.goTo(tween(from, to, ease(t)));
      flight.current = requestAnimationFrame(step);
    };
    flight.current = requestAnimationFrame(step);
  }, [ready, view, focusKey, shot]);
  useEffect(() => stop, []);

  // A saved or chosen camera: the view's kind first, then the camera itself.
  const wanted = useRef<Shot | null>(null);
  const show = useCallback((next: Shot) => {
    wanted.current = next;
    setView(next.view);
    stage.current?.setView(next.view);
    stage.current?.goTo(next);
  }, []);
  // After the flight effect above, so a new view's own camera does not win.
  useEffect(() => { if (wanted.current?.view === view) stage.current?.goTo(wanted.current); wanted.current = null; }, [view]);
  // The floor TV's camera: the view's kind is taken while drawing, the camera is moved after.
  const [applied, setApplied] = useState<ShotOrKind | null>(null);
  if (shot && shot !== applied) {
    setApplied(shot);
    setView(shot.view);
  }
  useEffect(() => {
    if (!shot) return;
    stage.current?.setView(shot.view);
    if ("position" in shot) stage.current?.goTo(shot);
  }, [ready, shot, view]);
  useImperativeHandle(ref, () => ({ shot: () => (stage.current ? { view, ...stage.current.pose() } : null), show }), [view, show]);

  return (
    <div className={fill ? "flex h-full flex-col" : undefined}>
      {planMissing && <p className="mb-2 text-sm text-ink-muted">The floor plan drawing could not be loaded, so its walls are not shown.</p>}
      <div ref={region} tabIndex={0} role="region" data-line-3d data-view={view} data-look={look} data-theme={look}
        aria-label="Line in 3D. Arrow keys move, plus and minus zoom, 0 resets the view. The list beside it has every machine."
        onKeyDown={(e) => {
          if (e.target === e.currentTarget && stage.current?.key(e.key)) { stop(); e.preventDefault(); }
        }}
        // The browser scrolls a clipped box to show a focused child; the camera turns instead.
        onScroll={(e) => { e.currentTarget.scrollTop = 0; e.currentTarget.scrollLeft = 0; }}
        className={cx("relative touch-none select-none overflow-hidden rounded-lg border border-line bg-surface-sunken", fill && "min-h-0 flex-1")}
        style={fill ? undefined : { height: tall ?? "min(70vh, 44rem, 105vw)" }}>
        <div ref={host} className="absolute inset-0 cursor-grab"
          onPointerDown={(e) => { stop(); press.current = { x: e.clientX, y: e.clientY }; }}
          onClick={(e) => {
            const from = press.current;
            if (!from || Math.hypot(e.clientX - from.x, e.clientY - from.y) > 6) return; // a drag, not a tap
            const id = stage.current?.pick(e.clientX, e.clientY);
            if (id) onSelect(id);
          }} />
        <div ref={words} className="pointer-events-none absolute inset-0">
          {drawn.map((i) => {
            const id = i.machine_id!, priority = labels.get(id), chips = marks?.get(id);
            if (priority === undefined && !chips?.length) return null;
            const name = i.machine_name ?? i.label, status = statusOf(byMachine.get(id)), constraint = id === constraintId;
            return (
              <div key={id} data-map-label={`m:${id}`} data-priority={priority ?? PRIORITY.other} role="group"
                aria-label={[machineSentence(name, status, constraint), ...(chips ?? []).map((m) => m.text)].join(", ")}
                data-machine={id} data-state={status.state} data-constraint={constraint || undefined}
                onFocus={() => stage.current?.reveal(id)}
                className={cx(LABEL, "pointer-events-auto max-w-44 max-md:max-w-40", id === selected && "rounded-md outline-3 outline-accent")}>
                {/* The words are a picture under the button (as on the 2D map), so the button keeps one plain name. */}
                <div aria-hidden>
                  {priority !== undefined
                    ? <MachineWords name={name} status={status} constraint={constraint} marks={chips} minutes={minutes.get(id) ?? null} />
                    : <MarkChips marks={chips!} />}
                </div>
                <button type="button" aria-label={`Machine card: ${name}`} onClick={() => onSelect(id)}
                  className="absolute inset-0 cursor-pointer rounded-md focus-visible:outline-2 focus-visible:outline-focus" />
              </div>
            );
          })}
          {areaLabels.map((a) => (
            <button key={a.id} type="button" data-map-label={`a:${a.id}`} data-priority={PRIORITY.area} onClick={() => onArea(a.id)}
              className={cx(LABEL, "pointer-events-auto max-w-48 cursor-pointer max-md:max-w-40")}>
              <AreaWords name={a.name} summary={a.summary} />
            </button>
          ))}
        </div>
        {!ready && <p role="status" className="pointer-events-none absolute inset-x-0 top-1/2 text-center text-sm text-ink-muted">Loading the 3D view</p>}
      </div>
      {!fill && (
        <div className="mt-2 flex flex-wrap gap-1">
          {VIEWS.map(([key, label]) => (
            <Button key={key} size="sm" aria-pressed={view === key} variant={view === key ? "primary" : "secondary"}
              onClick={() => setView(key)}>{label}</Button>
          ))}
          <Button size="sm" aria-label="Zoom in" disabled={view === "walk"} onClick={() => stage.current?.key("+")}>+</Button>
          <Button size="sm" aria-label="Zoom out" disabled={view === "walk"} onClick={() => stage.current?.key("-")}>−</Button>
          <Button size="sm" onClick={() => stage.current?.key("0")}>Reset view</Button>
          <div className="w-56">
            <Select aria-label="Look of the 3D view" value={look} onChange={(e) => { if (isLook(e.target.value)) choose(e.target.value); }}>
              <option value="light">Light</option>
              <option value="dark">Dark</option>
              <option value="contrast">High contrast (floor TV)</option>
            </Select>
          </div>
          {tools}
        </div>
      )}
      {view === "walk" && (
        <div className="mt-2 flex flex-wrap gap-1">
          {WALK.map(([key, label]) => <Button key={key} size="sm" onClick={() => stage.current?.key(key)}>{label}</Button>)}
        </div>
      )}
    </div>
  );
}
