"use client";
/**
 * "Machines to place" and "Floor": left of the drawing on a wide screen, strips above it on a tablet. A machine is pressed
 * (it lands on a free spot in view) or dragged onto the floor, at its best known size with its shape and the source of
 * that size (brief 352). The list is searched, grouped by area and in flow order; "Place all" sets a row to arrange.
 */
import { useEffect, useId, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import { Button, Input } from "@/components/ui/primitives";
import type { Shape } from "@/features/machine-models/shape";
import type { MachineRef, ShapeKind } from "./logic";
import { ShapeIcon } from "./look";
import { TAP } from "./panel";
import { PARTS, sizeLine, type MachineSize } from "./sizes";
import type { Part } from "./types";
import type { Unit } from "./units";

const DRAWN: [ShapeKind, string][] = [["conveyor", "Draw conveyor"], ["wall", "Draw wall"], ["zone", "Draw zone"], ["label", "Add label"]];
const LIST = "flex gap-2 overflow-x-auto pb-1 lg:max-h-96 lg:flex-col lg:overflow-y-auto lg:overflow-x-hidden";

export type Picked = { machine: MachineRef } | { part: Part };
export interface Area { id: string; name: string; machine_ids: string[] }

interface Group { name: string | null; machines: MachineRef[] }

/** In the order given (flow order), then cut by area; machines in no area come last. */
export function groupByArea(machines: readonly MachineRef[], areas: readonly Area[]): Group[] {
  if (!areas.length) return [{ name: null, machines: [...machines] }];
  const home = new Map(areas.flatMap((a) => a.machine_ids.map((id) => [id, a.id] as const)));
  const groups: Group[] = areas.map((a) => ({ name: a.name, machines: machines.filter((m) => home.get(m.id) === a.id) }));
  groups.push({ name: "No area", machines: machines.filter((m) => !home.has(m.id)) });
  return groups.filter((g) => g.machines.length);
}

export function Library({ missing, total, sizes, shapes, areas, unit, draw, onDraw, onPlace, onPlaceAll, onCopy, wanted, scale }: {
  /** In flow order. */
  missing: MachineRef[]; total: number;
  sizes: ReadonlyMap<string, MachineSize>; shapes: ReadonlyMap<string, Shape | null>; areas: readonly Area[]; unit: Unit;
  draw: ShapeKind | null; onDraw: (k: ShapeKind | null) => void;
  /** `drop` is where on the screen it was let go; none when it was pressed. False: not on the drawing. */
  onPlace: (what: Picked, drop?: { x: number; y: number }) => void;
  onPlaceAll: () => void;
  onCopy: () => void;
  /** A machine the checks list pointed at: shown and focused. */
  wanted: { id: string } | null;
  /** Screen pixels in one millimetre at that point of the screen; null when it is not over the floor. */
  scale: (x: number, y: number) => number | null;
}) {
  const list = useRef<HTMLDivElement>(null);
  const ids = useId();
  const [search, setSearch] = useState("");
  const [ghost, setGhost] = useState<{ name: string; x: number; y: number; w: number; d: number; shape: Shape | null; px: number | null } | null>(null);
  const dragged = useRef(false);
  /** Below a wide screen the floor comes first: the two lists open from a button each (brief 353). */
  const [openList, setList] = useState<"draw" | "add" | null>(null);
  const shown = (which: "draw" | "add") => (openList === which ? "" : "max-lg:hidden");

  useEffect(() => {
    if (!wanted) return;
    const el = list.current?.querySelector<HTMLButtonElement>(`[data-machine="${CSS.escape(wanted.id)}"]`);
    el?.scrollIntoView({ block: "nearest", inline: "nearest" });
    el?.focus();
  }, [wanted]);

  const down = (e: ReactPointerEvent, what: Picked, look: { name: string; w: number; d: number; shape: Shape | null }) => {
    if (e.button !== 0) return;
    const from = [e.clientX, e.clientY];
    dragged.current = false;
    const move = (ev: PointerEvent) => {
      dragged.current ||= Math.hypot(ev.clientX - from[0], ev.clientY - from[1]) > 8;
      if (dragged.current) setGhost({ ...look, x: ev.clientX, y: ev.clientY, px: scale(ev.clientX, ev.clientY) });
    };
    const end = (ev: PointerEvent) => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", end);
      window.removeEventListener("pointercancel", end);
      setGhost(null);
      // The click that follows a drag comes before this; a later key press is not part of the drag.
      setTimeout(() => { dragged.current = false; });
      if (dragged.current && ev.type === "pointerup") onPlace(what, { x: ev.clientX, y: ev.clientY });
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
  };
  const press = (what: Picked) => () => { if (!dragged.current) onPlace(what); dragged.current = false; };

  const wantedText = search.trim().toLowerCase();
  const found = wantedText ? missing.filter((m) => m.name.toLowerCase().includes(wantedText)) : missing;

  return (
    <div className="space-y-3 lg:w-52 lg:shrink-0">
      <section aria-label="Machines to place" className={missing.length ? "space-y-2" : "flex flex-wrap items-center justify-between gap-2 lg:block lg:space-y-2"}>
        <h2 className={`text-sm font-semibold text-ink ${missing.length ? "" : "max-lg:sr-only"}`}>Machines to place{missing.length ? ` (${missing.length})` : ""}</h2>
        {!missing.length ? <p className="text-sm text-ink-muted">{total ? "All machines are on the floor." : "This line has no machines yet."}</p> : (
          <>
            {missing.length > 6 && <Input className={TAP} type="search" aria-label="Search machines" placeholder="Search" value={search} onChange={(e) => setSearch(e.target.value)} />}
            {missing.length > 1 && <Button className={`w-full ${TAP}`} onClick={onPlaceAll}>Place all</Button>}
            {!found.length && <p className="text-sm text-ink-muted">No machine of that name is left to place.</p>}
            <div ref={list} className={LIST}>
              {groupByArea(found, areas).map((g) => (
                <div key={g.name ?? "all"} className="flex gap-2 lg:flex-col">
                  {g.name && <h3 className="shrink-0 self-center text-xs font-semibold uppercase text-ink-muted lg:self-start">{g.name}</h3>}
                  <ul className="flex gap-2 lg:flex-col">
                    {g.machines.map((m) => {
                      const size = sizes.get(m.id), shape = shapes.get(m.id) ?? null, about = `${ids}-${m.id}`;
                      return (
                        <li key={m.id} className="w-44 shrink-0 lg:w-auto">
                          {/* A sideways swipe scrolls the strip on a tablet; a drag towards the floor places the machine. */}
                          <Button data-machine={m.id} className={`w-full touch-pan-x justify-start gap-2 lg:touch-pan-y ${TAP}`} aria-label={`Place ${m.name}`}
                            aria-describedby={size ? about : undefined} onClick={press({ machine: m })}
                            onPointerDown={(e) => down(e, { machine: m }, { name: m.name, w: size?.width_mm ?? 2000, d: size?.depth_mm ?? 2000, shape })}>
                            <ShapeIcon shape={shape} w={size?.width_mm ?? 1} d={size?.depth_mm ?? 1} />
                            <span className="truncate">{m.name}</span>
                          </Button>
                          {size && <p id={about} title={size.note} className="px-1 pt-0.5 text-xs text-ink-muted">{sizeLine(size, unit)}</p>}
                        </li>
                      );
                    })}
                  </ul>
                </div>
              ))}
            </div>
          </>
        )}
        <Button variant="ghost" className={`${missing.length ? "w-full" : "lg:w-full"} ${TAP}`} onClick={onCopy}>Copy from another line</Button>
      </section>
      <section aria-label="Floor">
        <h2 className="mb-1 text-sm font-semibold text-ink">Floor</h2>
        <div className="grid grid-cols-2 gap-2 lg:hidden">
          <Button className={TAP} variant={draw ? "primary" : "secondary"} aria-expanded={openList === "draw"} onClick={() => setList(openList === "draw" ? null : "draw")}>Draw</Button>
          <Button className={TAP} aria-expanded={openList === "add"} onClick={() => setList(openList === "add" ? null : "add")}>Add to floor</Button>
        </div>
        <ul className={`grid grid-cols-2 gap-2 md:grid-cols-4 lg:grid-cols-2 ${openList ? "max-lg:mt-2" : ""}`}>
          {DRAWN.map(([k, label]) => (
            <li key={k} className={`lg:col-span-2 ${shown("draw")}`}>
              <Button className={`h-full w-full justify-start md:px-1 lg:px-2 ${TAP}`} variant={draw === k ? "primary" : "secondary"} aria-pressed={draw === k}
                onClick={() => { setList(null); onDraw(draw === k ? null : k); }}>{label}</Button>
            </li>
          ))}
          {(Object.keys(PARTS) as Part[]).map((part) => (
            <li key={part} className={shown("add")}>
              <Button className={`h-full w-full touch-pan-x justify-start whitespace-normal text-left lg:px-2 ${TAP}`} aria-label={`Add ${PARTS[part].name.toLowerCase()}`} onClick={() => { press({ part })(); setList(null); }}
                onPointerDown={(e) => down(e, { part }, { name: PARTS[part].name, w: PARTS[part].w, d: PARTS[part].d, shape: null })}>{PARTS[part].name}</Button>
            </li>
          ))}
        </ul>
      </section>
      {ghost && (ghost.px ? (
        <div aria-hidden className="pointer-events-none fixed z-50 -translate-x-1/2 -translate-y-1/2 border-2 border-accent bg-accent-soft/70"
          style={{ left: ghost.x, top: ghost.y, width: ghost.w * ghost.px, height: ghost.d * ghost.px }}>
          <span className="absolute left-0 top-full whitespace-nowrap text-xs text-ink">{ghost.name}</span>
        </div>
      ) : (
        <div aria-hidden className="pointer-events-none fixed z-50 -translate-x-1/2 -translate-y-full rounded-md border border-accent bg-accent-soft px-2 py-1 text-sm text-ink shadow-pop"
          style={{ left: ghost.x, top: ghost.y - 24 }}>{ghost.name}</div>
      ))}
    </div>
  );
}
