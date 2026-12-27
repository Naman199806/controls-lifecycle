"use client";
/** A machine opened close up (brief 342): its sensors, faults and spare parts from its card (309), which the server
 *  trims by role. A part is shown at a place only because a person tapped that place; every other part is in the list. */
import { useEffect, useRef, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, cx, Input } from "@/components/ui/primitives";
import { API_CONFIGURED } from "@/lib/api";
import { getSummary } from "../machine-card/api";
import { statusOf } from "../line-map/state";
import type { Layout } from "../line-map/types";
import type { LiveMachine } from "../live/types";
import { useYourName } from "../machine-record/use-your-name";
import { useLoad } from "../plants/use-load";
import { getPlaces, placePart, removePart, type PartPlaces } from "./api";
import { getMachineModels } from "./models";
import { partList, sideWords, toLocal, toWorld, type Local } from "./places";
import { blocks, projectPoint, type Pose } from "./scene";
import { frameOf } from "./shapes";
import { createStage, type Stage } from "./stage";
import type { LookName } from "./surroundings";

const MARGIN_MM = 1500;
/** Taps that do not need an eye or a mouse. */
const SIDES: [string, Local][] = [
  ["Front", { x: 0, y: 0.5, z: 0.5 }], ["Back", { x: 0, y: 0.5, z: -0.5 }], ["Left side", { x: -0.5, y: 0.5, z: 0 }],
  ["Right side", { x: 0.5, y: 0.5, z: 0 }], ["Top", { x: 0, y: 1, z: 0 }],
];

/** The one machine on its own floor, so it can be turned and looked at from every side. */
function alone(layout: Layout, machineId: string): Layout | null {
  const item = layout.items.find((i) => i.machine_id === machineId);
  if (!item) return null;
  const xs = item.footprint.map((p) => p[0]), ys = item.footprint.map((p) => p[1]);
  const left = Math.min(...xs), top = Math.min(...ys);
  return {
    ...layout, background: null, links: [],
    items: [{ ...item, footprint: item.footprint.map(([x, y]) => [x - left + MARGIN_MM, y - top + MARGIN_MM] as [number, number]) }],
    width_mm: Math.max(...xs) - left + 2 * MARGIN_MM, depth_mm: Math.max(...ys) - top + 2 * MARGIN_MM,
  };
}

export function CloseUp({ machineId, name, layout, live, look, light }: {
  machineId: string; name: string; layout: Layout; live: LiveMachine | undefined; look: LookName; light: boolean;
}) {
  const [open, setOpen] = useState(false);
  return (
    <Card data-close-up={machineId} className="mt-3 px-4 py-2 text-sm text-ink">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-semibold">{name} close up</p>
        <Button size="sm" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Close" : "Look closer"}</Button>
      </div>
      {open && <Open key={machineId} machineId={machineId} name={name} layout={layout} live={live} look={look} light={light} />}
    </Card>
  );
}

function Open({ machineId, name, layout, live, look, light }: {
  machineId: string; name: string; layout: Layout; live: LiveMachine | undefined; look: LookName; light: boolean;
}) {
  const summary = useLoad(() => getSummary(machineId, "first"), [machineId]);
  const kept = useLoad(() => getPlaces(machineId), [machineId]);
  const [saved, setSaved] = useState<PartPlaces | null>(null);
  const [placing, setPlacing] = useState<string | null>(null);
  const [yourName, setYourName] = useYourName();
  const [error, setError] = useState<unknown>(null);
  const [seen, setSeen] = useState<{ camera: Pose; width: number; height: number } | null>(null);
  const [failed, setFailed] = useState(false);
  const host = useRef<HTMLDivElement>(null);
  const stage = useRef<Stage | null>(null);
  const [ready, setReady] = useState(0);
  const press = useRef<{ x: number; y: number } | null>(null);
  const one = alone(layout, machineId);
  const drawing = `${layout.version}:${machineId}:${look}`;
  const latest = useRef({ one, look, light });
  useEffect(() => { latest.current = { one, look, light }; });

  useEffect(() => {
    let gone = false, made: Stage | null = null;
    (async () => {
      const { one: drawn, look: chosen, light: weak } = latest.current;
      if (!drawn) return;
      const models = await getMachineModels([machineId]);
      if (gone) return;
      made = await createStage(host.current!, {
        layout: drawn, models, light: weak, look: chosen, plan: [], onLost: () => setFailed(true),
        onFrame: (_, camera) => setSeen({ camera, width: host.current!.clientWidth, height: host.current!.clientHeight }),
      });
      if (gone) return made.dispose();
      stage.current = made;
      setReady((n) => n + 1);
    })().catch(() => { if (!gone) setFailed(true); });
    return () => { gone = true; stage.current = null; made?.dispose(); };
  }, [drawing, machineId]);
  useEffect(() => {
    if (live) stage.current?.update([live], new Map([[machineId, statusOf(live).state]]), null);
  }, [ready, live, machineId]);

  const places = saved ?? kept.data;
  const sections = summary.data?.sections;
  const spares = sections?.spares?.items ?? [];
  const canPlace = !!places?.can_place;
  const parts = partList(spares, places?.places ?? []);
  const block = one && blocks(one).find((b) => b.machineId === machineId);
  const frame = block ? frameOf(block.ring, block.rotationDeg) : null;

  const act = async (work: () => Promise<PartPlaces>) => {
    setError(null);
    try { setSaved(await work()); setPlacing(null); } catch (e) { setError(e); }
  };
  const put = (at: Local) => {
    if (placing && yourName.trim()) void act(() => placePart(machineId, { catalog_number: placing, ...at, your_name: yourName.trim() }));
  };

  /** A pin's spot on the picture; `behind` when its side of the machine faces away. */
  const pin = (at: Local) => {
    if (!seen || !frame || !block) return null;
    const world = toWorld(frame, block.height, at), spot = projectPoint(seen.camera, seen, world);
    const out = toWorld(frame, block.height, at.y >= 0.999 ? { ...at, y: 1.2 } : Math.abs(at.x) >= Math.abs(at.z) ? { ...at, x: at.x * 1.2 } : { ...at, z: at.z * 1.2 });
    const behind = [0, 1, 2].reduce((sum, i) => sum + (out[i] - world[i]) * (seen.camera.position[i] - world[i]), 0) < 0;
    return spot.inView ? { ...spot, behind } : null;
  };

  return (
    <div className="space-y-3 pt-2">
      {!API_CONFIGURED && <p className="text-ink-muted">Sample data. Places you set here stay in this browser.</p>}
      {(error ?? summary.error ?? kept.error) != null && <ErrorNotice error={error ?? summary.error ?? kept.error} />}
      {one && !failed && (
        <div data-close-up-view tabIndex={0} role="region" aria-label={`${name} close up. Drag or use the arrow keys to move, plus and minus to zoom.`}
          onKeyDown={(e) => { if (e.target === e.currentTarget && stage.current?.key(e.key)) e.preventDefault(); }}
          className={cx("relative h-72 touch-none select-none overflow-hidden rounded-lg border bg-surface-sunken", placing ? "border-accent" : "border-line")}>
          <div ref={host} className="absolute inset-0 cursor-crosshair"
            onPointerDown={(e) => { press.current = { x: e.clientX, y: e.clientY }; }}
            onClick={(e) => {
              const from = press.current;
              if (!placing || !from || Math.hypot(e.clientX - from.x, e.clientY - from.y) > 6 || !frame || !block) return;
              const hit = stage.current?.pickPoint(e.clientX, e.clientY);
              if (hit) put(toLocal(frame, block.height, hit.point));
            }} />
          {parts.placed.map((p) => {
            const at = pin(p);
            return at && (
              <span key={p.catalog_number} data-pin={p.catalog_number} data-behind={at.behind || undefined}
                style={{ left: at.x, top: at.y }}
                className={cx("pointer-events-none absolute -translate-x-1/2 -translate-y-full rounded-md border-2 border-accent bg-surface px-1.5 text-xs font-semibold", at.behind && "opacity-40")}>
                {p.catalog_number}
              </span>
            );
          })}
        </div>
      )}
      {placing && (
        <div role="group" aria-label={`Place ${placing}`} className="rounded-md border-2 border-accent p-2">
          <p className="font-semibold">Tap the machine where {placing} is, or choose a side.</p>
          <label className="mt-1 flex flex-wrap items-center gap-2">Your name
            <Input value={yourName} maxLength={120} onChange={(e) => setYourName(e.target.value)} className="min-h-11 w-48" />
          </label>
          {!yourName.trim() && <p className="text-ink-muted">A place is saved with who set it, so give your name first.</p>}
          <div className="mt-1 flex flex-wrap gap-1">
            {SIDES.map(([label, at]) => <Button key={label} size="sm" disabled={!yourName.trim()} onClick={() => put(at)}>{label}</Button>)}
            <Button size="sm" variant="ghost" onClick={() => setPlacing(null)}>Cancel</Button>
          </div>
        </div>
      )}
      {sections && (
        <div className="grid gap-3 sm:grid-cols-3">
          {sections.data_points && (
            <section data-sensors>
              <h3 className="font-semibold">Sensors and signals</h3>
              <ul>{sections.data_points.points.map((p) => <li key={p.name}>{p.name}: <span className="tabular-nums">{p.value ?? "no value"}{p.unit ? ` ${p.unit}` : ""}</span></li>)}</ul>
              {!sections.data_points.points.length && <p className="text-ink-muted">No signal is mapped.</p>}
            </section>
          )}
          {sections.alarms && (
            <section data-faults>
              <h3 className="font-semibold">Faults now</h3>
              <ul>{sections.alarms.active.map((a, i) => <li key={i}>{[a.code, a.text].filter(Boolean).join(" ")}</li>)}</ul>
              {!sections.alarms.active.length && <p className="text-ink-muted">No active alarm.</p>}
            </section>
          )}
          {sections.spares && (
            <section data-parts>
              <h3 className="font-semibold">Spare parts</h3>
              <ul className="space-y-1">
                {parts.placed.map((p) => (
                  <li key={p.catalog_number} data-placed={p.catalog_number}>
                    <span className="font-semibold">{p.catalog_number}</span>{p.spare?.description ? ` ${p.spare.description}` : ""}: {sideWords(p)}.
                    <span className="block text-xs text-ink-muted">Placed by {p.placed_by}, {new Date(p.placed_at).toLocaleDateString("en-GB")}{p.spare ? "" : ". No longer on this machine's parts list"}</span>
                    {canPlace && (
                      <span className="flex gap-1">
                        <Button size="sm" variant="ghost" aria-label={`Move ${p.catalog_number}`} onClick={() => setPlacing(p.catalog_number)}>Move</Button>
                        <Button size="sm" variant="ghost" aria-label={`Take ${p.catalog_number} off the machine`} onClick={() => void act(() => removePart(machineId, p.catalog_number))}>Take off</Button>
                      </span>
                    )}
                  </li>
                ))}
                {parts.unplaced.map((s) => (
                  <li key={s.catalog_number} data-unplaced={s.catalog_number}>
                    <span className="font-semibold">{s.catalog_number}</span>{s.description ? ` ${s.description}` : ""}: no place set.
                    {canPlace && <Button size="sm" variant="ghost" className="ml-1" aria-label={`Place ${s.catalog_number} on the machine`} onClick={() => setPlacing(s.catalog_number)}>Place</Button>}
                  </li>
                ))}
              </ul>
              {!spares.length && !parts.placed.length && <p className="text-ink-muted">No spare part is listed.</p>}
            </section>
          )}
        </div>
      )}
      {sections && !sections.spares && <p className="text-ink-muted">Your role does not see spare parts.</p>}
    </div>
  );
}
