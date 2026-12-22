"use client";
/** The line in 3D (brief 312). The scene is a canvas; each machine's name, state (word and glyph, never colour alone),
 *  stop reason and card (brief 309) are HTML on top, so they are read, reached by keyboard and tapped like on the 2D
 *  map. Hover or tap the machine or its label for the card; a mouse click opens the machine page. */
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Button, cx } from "@/components/ui/primitives";
import { machineItems } from "../line-map/geometry";
import { machineSentence, openMachine, useClickThrough } from "../line-map/machine-box";
import { MAP_STATES, statusOf, type MachineStatus } from "../line-map/state";
import type { Layout } from "../line-map/types";
import type { LiveMachine } from "../live/types";
import { MachineCard } from "../machine-card";
import { MarkChips } from "../map-overlays/controls";
import type { Mark, Marks } from "../map-overlays/types";
import { getMachineModels } from "./models";
import { unstack, type ViewName } from "./scene";
import { createStage, type Spot, type Stage } from "./stage";

const VIEWS: [ViewName, string][] = [["orbit", "Orbit view"], ["top", "Top view"], ["walk", "Walk height"]];
/** More labels than this are placed on every other drawing while the view moves: moving them costs the browser more
 *  than the 3D picture does (brief 318). They settle where they belong as soon as the view rests. */
const CROWDED = 30;
const WALK: [string, string][] = [["ArrowLeft", "Turn left"], ["ArrowUp", "Step forward"], ["ArrowDown", "Step back"], ["ArrowRight", "Turn right"]];

function Label({ machineId, name, status, constraint, marks, open, onOpenChange, onFocus, attach }: {
  machineId: string; marks?: ReadonlyArray<Mark>; name: string; status: MachineStatus; constraint: boolean; open: boolean;
  onOpenChange: (open: boolean) => void; onFocus: () => void; attach: (el: HTMLDivElement | null) => void;
}) {
  const clickThrough = useClickThrough(machineId);
  const s = MAP_STATES[status.state];
  return (
    <div ref={attach} role="group" aria-label={[machineSentence(name, status, constraint), ...(marks ?? []).map((m) => m.text)].join(", ")} data-machine={machineId}
      data-state={status.state} data-constraint={constraint || undefined} onFocus={onFocus}
      className="absolute left-0 top-0 w-max max-w-44 opacity-0 max-md:max-w-32 will-change-transform" {...clickThrough}>
      {/* The words are a picture under the card's button (as on the 2D map), so the button keeps one plain name. */}
      <div aria-hidden className={cx("flex flex-col items-center rounded-md border-2 px-1.5 py-0.5 text-center text-xs leading-tight", s.box)}>
        <span className="max-w-full truncate font-semibold text-ink">{name}</span>
        <span className={cx("font-semibold", s.pill)}>{s.glyph} {s.label}</span>
        {status.reason && <span data-reason className="line-clamp-2 break-words text-ink">{status.reason}</span>}
        {constraint && <span className="rounded bg-accent px-1 font-semibold text-accent-ink">Holding the line back</span>}
        {!!marks?.length && <MarkChips marks={marks} className="pointer-events-none" />}
      </div>
      <MachineCard machineId={machineId} name={name} side="right" open={open} onOpenChange={onOpenChange}
        className="absolute inset-0 cursor-pointer rounded-md">
        <span className="sr-only">{machineSentence(name, status, constraint)}</span>
      </MachineCard>
    </div>
  );
}

export function Line3D({ layout, machines, constraintId, marks, light, startedAt, onFail }: {
  layout: Layout; marks?: Marks; machines: ReadonlyArray<LiveMachine>; constraintId: string | null;
  /** A weak device that asked for 3D anyway. */
  light: boolean;
  /** performance.now() when the layout arrived: the first drawing reports how long it took (data-draw-ms). */
  startedAt?: number;
  onFail: () => void;
}) {
  const region = useRef<HTMLDivElement>(null);
  const host = useRef<HTMLDivElement>(null);
  const stage = useRef<Stage | null>(null);
  const labels = useRef(new Map<string, HTMLDivElement>());
  // Label sizes, measured once: reading them on every frame makes the browser lay the page out again.
  const sizes = useRef({ width: 0, of: new Map<string, { w: number; h: number }>() });
  const [ready, setReady] = useState(0);
  const [view, setView] = useState<ViewName>("orbit");
  const [open, setOpen] = useState<string | null>(null);
  const press = useRef<{ x: number; y: number; type: string } | null>(null);
  const hover = useRef<{ id: string | null; timer?: ReturnType<typeof setTimeout> }>({ id: null });
  const fail = useRef(onFail);
  useEffect(() => { fail.current = onFail; });
  // A render can change a label's words (state, stop reason, overlay marks): measure again.
  useLayoutEffect(() => { sizes.current.of.clear(); });

  const drawn = machineItems(layout);
  const ids = drawn.map((i) => i.machine_id!);
  // Polls return a new object each time; the scene is rebuilt only when the drawing itself changes.
  const drawing = `${layout.version}:${layout.published_at}:${ids.join()}`;
  const latest = useRef({ layout, ids, startedAt, light });
  useEffect(() => { latest.current = { layout, ids, startedAt, light }; });

  const trailing = useRef<{ skipped: boolean; timer?: ReturnType<typeof setTimeout> }>({ skipped: false });
  useEffect(() => () => clearTimeout(trailing.current.timer), []);

  const place = useCallback((spots: ReadonlyMap<string, Spot>) => {
    const box = host.current, el = region.current;
    if (!box || !el) return;
    const width = box.clientWidth, height = box.clientHeight;
    // Labels are narrower on a narrow screen.
    if (width !== sizes.current.width) { sizes.current.width = width; sizes.current.of.clear(); }
    const sized = [...spots].flatMap(([id, spot]) => {
      const label = labels.current.get(id);
      if (!label) return [];
      let measured = sizes.current.of.get(id);
      if (!measured?.w) sizes.current.of.set(id, (measured = { w: label.offsetWidth, h: label.offsetHeight }));
      const { w, h } = measured;
      // An off-screen label stays at the edge, unseen: still in the tab order, and focus turns the camera to it.
      return [{ label, spot, w, h, x: Math.min(width - w / 2, Math.max(w / 2, spot.x)), y: Math.min(height, Math.max(h, spot.y)) }];
    });
    for (const { label, spot, w, h, x, y } of [...unstack(sized.filter((s) => s.spot.inView)), ...sized.filter((s) => !s.spot.inView)]) {
      label.style.transform = `translate(${Math.round(x - w / 2)}px, ${Math.round(y - h)}px)`;
      // Written only when it changes: each write makes the browser restyle the label.
      const opacity = spot.inView ? "1" : "0";
      if (label.style.opacity !== opacity) {
        label.style.opacity = opacity;
        label.style.pointerEvents = spot.inView ? "" : "none";
      }
      label.dataset.at = `${Math.round(spot.bodyX)},${Math.round(spot.bodyY)}`;
    }
  }, []);

  const onFrame = useCallback((spots: ReadonlyMap<string, Spot>, camera: { position: number[] }, calls: number) => {
    const el = region.current!;
    const turn = trailing.current;
    clearTimeout(turn.timer);
    turn.skipped = spots.size > CROWDED && !turn.skipped && el.dataset.frames != null;
    if (turn.skipped) turn.timer = setTimeout(() => place(spots), 80);
    else place(spots);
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
      const models = await getMachineModels(latest.current.ids);
      if (gone) return;
      made = await createStage(host.current!, { layout: latest.current.layout, models, light: latest.current.light, onFrame, onLost: () => fail.current() });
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
  useEffect(() => { stage.current?.setView(view); }, [ready, view]);

  const hoverAt = (id: string | null) => {
    if (hover.current.id === id) return;
    hover.current.id = id;
    clearTimeout(hover.current.timer);
    if (id) hover.current.timer = setTimeout(() => setOpen(id), 200);
  };
  useEffect(() => () => clearTimeout(hover.current.timer), []);

  return (
    <div>
      <div className="mb-2 flex flex-wrap gap-1">
        {VIEWS.map(([key, label]) => (
          <Button key={key} size="sm" aria-pressed={view === key} variant={view === key ? "primary" : "secondary"}
            onClick={() => setView(key)}>{label}</Button>
        ))}
        <Button size="sm" aria-label="Zoom in" disabled={view === "walk"} onClick={() => stage.current?.key("+")}>+</Button>
        <Button size="sm" aria-label="Zoom out" disabled={view === "walk"} onClick={() => stage.current?.key("-")}>−</Button>
        <Button size="sm" onClick={() => stage.current?.key("0")}>Reset view</Button>
      </div>
      <div ref={region} tabIndex={0} role="region" data-line-3d data-view={view}
        aria-label="Line in 3D. Arrow keys move, plus and minus zoom, 0 resets the view; Tab goes from machine to machine."
        onKeyDown={(e) => {
          if (e.target === e.currentTarget && stage.current?.key(e.key)) e.preventDefault();
        }}
        // The browser scrolls a clipped box to show a focused child; the camera turns instead.
        onScroll={(e) => { e.currentTarget.scrollTop = 0; e.currentTarget.scrollLeft = 0; }}
        className="relative touch-none select-none overflow-hidden rounded-lg border border-line bg-surface-sunken"
        style={{ height: "min(70vh, 44rem)" }}>
        <div ref={host} className="absolute inset-0 cursor-grab"
          onPointerDown={(e) => { press.current = { x: e.clientX, y: e.clientY, type: e.pointerType }; hoverAt(null); }}
          onPointerMove={(e) => { if (e.pointerType === "mouse" && !e.buttons) hoverAt(stage.current?.pick(e.clientX, e.clientY) ?? null); }}
          onPointerLeave={() => hoverAt(null)}
          onClick={(e) => {
            const from = press.current;
            if (!from || Math.hypot(e.clientX - from.x, e.clientY - from.y) > 6) return; // a drag, not a tap
            const id = stage.current?.pick(e.clientX, e.clientY);
            if (!id) return;
            if (from.type === "mouse") openMachine(id);
            else setTimeout(() => setOpen(id)); // after the popover has handled this tap as an outside press
          }} />
        {drawn.map((i) => {
          const id = i.machine_id!;
          return (
            <Label key={id} machineId={id} name={i.machine_name ?? i.label} status={statusOf(byMachine.get(id))}
              constraint={id === constraintId} marks={marks?.get(id)} open={open === id}
              onOpenChange={(next) => setOpen((now) => (next ? id : now === id ? null : now))}
              onFocus={() => stage.current?.reveal(id)}
              attach={(el) => { if (el) labels.current.set(id, el); else labels.current.delete(id); }} />
          );
        })}
        {!ready && <p role="status" className="pointer-events-none absolute inset-x-0 top-1/2 text-center text-sm text-ink-muted">Loading the 3D view</p>}
      </div>
      {view === "walk" && (
        <div className="mt-2 flex flex-wrap gap-1">
          {WALK.map(([key, label]) => <Button key={key} size="sm" onClick={() => stage.current?.key(key)}>{label}</Button>)}
        </div>
      )}
    </div>
  );
}
