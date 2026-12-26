"use client";
/**
 * Brief 353: the draft drawn by the real 3D view (features/line-3d), beside the floor. Loaded only when "See in 3D" is
 * pressed. The picture is made again when the drawing changes, with the camera where it was; while something is being
 * dragged a capable device also shows where it is going, and a weak one draws after the hand is lifted. A machine picked
 * here is picked in the drawing, and the other way round.
 */
import { useCallback, useEffect, useRef, useState, type RefObject } from "react";
import { Button, Card } from "@/components/ui/primitives";
import { getBackground } from "../layout-import/api";
import { getMachineModels } from "../line-3d/models";
import { projectPoint, type ViewName } from "../line-3d/scene";
import { createStage, type Spot, type Stage } from "../line-3d/stage";
import { detectSupport, type Support } from "../line-3d/support";
import { lookOf, planSurrounds, type Surround } from "../line-3d/surroundings";
import type { Layout } from "../line-map/types";
import type { LineModel } from "../machine-models/api";
import type { MachineRef } from "./logic";
import type { Shapes } from "./layers";
import { TAP } from "./panel";
import type { Drawing, Item } from "./types";

/** Given the items being dragged (or null when let go), draws where they are going. */
export type LiveRef = RefObject<((moving: readonly Item[] | null) => void) | null>;

/** A change is drawn this soon after it lands, so a held arrow key does not build a picture per press. */
const SETTLE_MS = 60;
const VIEWS: [ViewName, string][] = [["orbit", "Orbit view"], ["top", "Top view"]];

const asLayout = (d: Drawing, names: ReadonlyMap<string, string>): Layout => ({
  ...d, version: 0, status: "draft", current: false, revision: 0, restored_from: null, created_by: null, created_at: "", published_by: null, published_at: null,
  items: d.items.map((i) => ({ ...i, locked: !!i.locked, size_note: i.size_note ?? "", machine_name: (i.machine_id && names.get(i.machine_id)) || null })),
});

export default function Draft3D({ lineId, drawing, machines, shapes, selected, onSelect, liveRef, onClose }: {
  lineId: string; drawing: Drawing; machines: readonly MachineRef[]; shapes: Shapes;
  selected: readonly string[];
  onSelect: (itemId: string) => void;
  liveRef: LiveRef;
  onClose: () => void;
}) {
  const [support] = useState<Support>(detectSupport);
  const [built, setBuilt] = useState(0);
  const [failed, setFailed] = useState(false);
  const [view, setView] = useState<ViewName>("orbit");
  const host = useRef<HTMLDivElement>(null);
  const region = useRef<HTMLDivElement>(null);
  const going = useRef<SVGPathElement>(null);
  const tag = useRef<HTMLDivElement>(null);
  const current = useRef<{ stage: Stage; el: HTMLElement } | null>(null);
  const models = useRef<{ ids: string; got: ReadonlyMap<string, LineModel> } | null>(null);
  const plan = useRef<{ id: string; got: Surround[] } | null>(null);
  const press = useRef<[number, number] | null>(null);

  const names = new Map(machines.map((m) => [m.id, m.name]));
  const picked = drawing.items.find((i) => i.id === selected[0])?.machine_id ?? null;
  const latest = useRef({ drawing, names, picked, shapes, view });
  useEffect(() => { latest.current = { drawing, names, picked, shapes, view }; });

  const placeTag = useCallback((spots: ReadonlyMap<string, Spot>) => {
    const el = tag.current, id = latest.current.picked;
    if (!el) return;
    const spot = id ? spots.get(id) : undefined;
    el.hidden = !spot?.inView;
    if (spot) el.style.transform = `translate(${Math.round(spot.x)}px, ${Math.round(spot.y)}px) translate(-50%, -100%)`;
  }, []);

  /** Draw the drawing as it is now into a new picture, then take the old one away. */
  useEffect(() => {
    if (support === "none" || failed) return;
    let gone = false;
    const changedAt = performance.now();
    const timer = setTimeout(() => void (async () => {
      const { drawing: d, names: known, shapes: shaped } = latest.current;
      const ids = d.items.flatMap((i) => (i.machine_id ? [i.machine_id] : []));
      const wanted = [...ids].sort().join();
      if (models.current?.ids !== wanted) models.current = { ids: wanted, got: await getMachineModels(ids) };
      const behind = support === "weak" ? null : d.background;
      if (behind && plan.current?.id !== behind.document_id) {
        // Without the plan drawing the floor is still shown.
        const svg = await getBackground(lineId, behind.document_id).catch(() => null);
        plan.current = { id: behind.document_id, got: svg ? planSurrounds(svg, behind) : [] };
      }
      if (gone || !host.current) return;
      const el = document.createElement("div");
      el.className = "absolute inset-0";
      host.current.appendChild(el);
      const old = current.current;
      let drawn = false;
      const stage = await createStage(el, {
        layout: asLayout(d, known), models: models.current!.got, light: support === "weak",
        // Every machine is asked for: an unknown one gets the plain block.
        shapes: new Map(ids.map((id) => [id, shaped.get(id) ?? null])),
        look: lookOf(null, null, false), plan: behind ? plan.current!.got : [],
        onFrame: (spots) => {
          placeTag(spots);
          if (drawn) return;
          drawn = true;
          old?.stage.dispose();
          old?.el.remove();
          if (region.current) region.current.dataset.followMs = String(Math.round(performance.now() - changedAt));
        },
        onLost: () => setFailed(true),
      });
      if (gone) { stage.dispose(); el.remove(); return; }
      if (old) stage.goTo(old.stage.pose());
      else stage.setView(latest.current.view);
      current.current = { stage, el };
      setBuilt((n) => n + 1);
    })().catch(() => { if (!gone) setFailed(true); }), current.current ? SETTLE_MS : 0);
    return () => { gone = true; clearTimeout(timer); };
  }, [drawing, shapes, support, failed, lineId, placeTag]);

  useEffect(() => () => {
    current.current?.stage.dispose();
    current.current?.el.remove();
    current.current = null;
  }, []);

  // The picked machine: a frame round it (the constraint's, which a draft has no other use for), and brought into view.
  useEffect(() => {
    const at = current.current?.stage;
    if (!at) return;
    at.update([], new Map(), picked);
    at.lookAt(picked ? [picked] : []);
    if (picked) at.reveal(picked);
  }, [built, picked]);

  // What is being dragged is drawn on top as outlines on the floor: no new picture until the hand is lifted.
  useEffect(() => {
    const draw = (moving: readonly Item[] | null) => {
      const path = going.current, at = current.current?.stage, box = region.current;
      if (!path) return;
      if (!moving?.length || !at || !box || support !== "ok") return path.setAttribute("d", "");
      const pose = at.pose(), size = { width: box.clientWidth, height: box.clientHeight };
      path.setAttribute("d", moving.slice(0, 60).map((item) => {
        const ring = item.footprint.map(([x, y]) => projectPoint(pose, size, [x / 1000, 0.05, y / 1000]));
        return ring.every((p) => p.ahead) ? `M${ring.map((p) => `${p.x.toFixed(0)} ${p.y.toFixed(0)}`).join("L")}Z` : "";
      }).join(""));
    };
    liveRef.current = draw;
    return () => { liveRef.current = null; };
  }, [liveRef, support]);

  const show = (next: ViewName) => { setView(next); current.current?.stage.setView(next); };

  return (
    <Card aria-label="3D view" data-draft-3d className="min-w-0 space-y-2 p-2">
      <div className="flex flex-wrap items-center gap-1">
        {VIEWS.map(([key, label]) => (
          <Button key={key} className={TAP} aria-pressed={view === key} variant={view === key ? "primary" : "secondary"} onClick={() => show(key)}>{label}</Button>
        ))}
        <Button className={`min-w-11 ${TAP}`} aria-label="Zoom in the 3D view" onClick={() => current.current?.stage.key("+")}>+</Button>
        <Button className={`min-w-11 ${TAP}`} aria-label="Zoom out the 3D view" onClick={() => current.current?.stage.key("-")}>−</Button>
        <Button variant="ghost" className={`ml-auto ${TAP}`} aria-label="Close the 3D view" onClick={onClose}>Close</Button>
      </div>
      {support === "none" || failed ? (
        <p data-no-3d className="rounded-md border border-line bg-surface px-3 py-6 text-sm text-ink">
          {failed ? "The 3D view stopped on this device. The drawing beside it still works." : "This device cannot draw 3D (no WebGL)."}
        </p>
      ) : (
        <>
          <div ref={region} role="region" aria-label="The draft in 3D. Pick a machine to pick it in the drawing." tabIndex={0}
            data-built={built} data-support={support} data-picked-machine={picked ?? ""}
            onKeyDown={(e) => { if (e.target === e.currentTarget && current.current?.stage.key(e.key)) e.preventDefault(); }}
            className="relative h-96 touch-none select-none overflow-hidden rounded-md border border-line bg-surface-sunken xl:h-144">
            <div ref={host} className="absolute inset-0 cursor-grab"
              onPointerDown={(e) => { press.current = [e.clientX, e.clientY]; }}
              onClick={(e) => {
                const from = press.current;
                if (!from || Math.hypot(e.clientX - from[0], e.clientY - from[1]) > 6) return; // a drag, not a tap
                const id = current.current?.stage.pick(e.clientX, e.clientY);
                const item = id ? latest.current.drawing.items.find((i) => i.machine_id === id) : undefined;
                if (item) onSelect(item.id);
              }} />
            <svg aria-hidden className="pointer-events-none absolute inset-0 h-full w-full">
              <path ref={going} data-going className="fill-none stroke-accent" strokeWidth={2} strokeDasharray="6 4" />
            </svg>
            <div ref={tag} hidden data-3d-picked className="pointer-events-none absolute left-0 top-0 w-max rounded-md border border-line bg-surface px-2 py-1 text-xs font-medium text-ink shadow-pop">
              {picked ? names.get(picked) : ""}
            </div>
            {!built && <p role="status" className="pointer-events-none absolute inset-x-0 top-1/2 text-center text-sm text-ink-muted">Loading the 3D view</p>}
          </div>
          {support === "weak" && <p className="text-xs text-ink-muted">This device is slow in 3D, so it draws after you let go.</p>}
        </>
      )}
    </Card>
  );
}
