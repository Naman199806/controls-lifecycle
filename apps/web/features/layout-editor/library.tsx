"use client";
/**
 * "Machines to place" and "Floor": left of the drawing on a wide screen, strips above it on a tablet. A machine is pressed
 * (it lands on a free spot in view) or dragged onto the floor. Brief 352 builds on this list.
 */
import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import { Button } from "@/components/ui/primitives";
import type { MachineRef, ShapeKind } from "./logic";
import { TAP } from "./panel";

const FLOOR: [ShapeKind, string][] = [["conveyor", "Draw conveyor"], ["zone", "Draw zone"], ["wall", "Draw wall"], ["label", "Add label"]];
const LIST = "flex gap-2 overflow-x-auto pb-1 lg:max-h-96 lg:flex-col lg:overflow-y-auto lg:overflow-x-hidden";

export function Library({ missing, total, draw, onDraw, onPlace, wanted }: {
  missing: MachineRef[]; total: number;
  draw: ShapeKind | null; onDraw: (k: ShapeKind | null) => void;
  /** `drop` is where on the screen it was let go; none when it was pressed. False: not on the drawing. */
  onPlace: (m: MachineRef, drop?: { x: number; y: number }) => void;
  /** A machine the checks list pointed at: shown and focused. */
  wanted: { id: string } | null;
}) {
  const list = useRef<HTMLUListElement>(null);
  const [ghost, setGhost] = useState<{ name: string; x: number; y: number } | null>(null);
  const dragged = useRef(false);

  useEffect(() => {
    if (!wanted) return;
    const el = list.current?.querySelector<HTMLButtonElement>(`[data-machine="${CSS.escape(wanted.id)}"]`);
    el?.scrollIntoView({ block: "nearest", inline: "nearest" });
    el?.focus();
  }, [wanted]);

  const down = (e: ReactPointerEvent, m: MachineRef) => {
    if (e.button !== 0) return;
    const from = [e.clientX, e.clientY];
    dragged.current = false;
    const move = (ev: PointerEvent) => {
      dragged.current ||= Math.hypot(ev.clientX - from[0], ev.clientY - from[1]) > 8;
      if (dragged.current) setGhost({ name: m.name, x: ev.clientX, y: ev.clientY });
    };
    const end = (ev: PointerEvent) => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", end);
      window.removeEventListener("pointercancel", end);
      setGhost(null);
      // The click that follows a drag comes before this; a later key press is not part of the drag.
      setTimeout(() => { dragged.current = false; });
      if (dragged.current && ev.type === "pointerup") onPlace(m, { x: ev.clientX, y: ev.clientY });
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
  };

  return (
    <div className="space-y-3 lg:w-48 lg:shrink-0">
      <section aria-label="Machines to place">
        <h2 className="mb-1 text-sm font-semibold text-ink">Machines to place{missing.length ? ` (${missing.length})` : ""}</h2>
        {!missing.length ? <p className="text-sm text-ink-muted">{total ? "All machines are on the floor." : "This line has no machines yet."}</p> : (
          <ul ref={list} className={LIST}>
            {missing.map((m) => (
              <li key={m.id} className="shrink-0">
                {/* A sideways swipe scrolls the strip on a tablet; a drag towards the floor places the machine. */}
                <Button data-machine={m.id} className={`w-full touch-pan-x justify-start lg:touch-pan-y ${TAP}`} aria-label={`Place ${m.name}`}
                  onPointerDown={(e) => down(e, m)} onClick={() => { if (!dragged.current) onPlace(m); dragged.current = false; }}>
                  <span className="truncate">{m.name}</span>
                </Button>
              </li>
            ))}
          </ul>
        )}
      </section>
      <section aria-label="Floor">
        <h2 className="mb-1 text-sm font-semibold text-ink">Floor</h2>
        <ul className="flex flex-wrap gap-2 lg:flex-col">
          {FLOOR.map(([k, label]) => (
            <li key={k}>
              <Button className={`w-full justify-start ${TAP}`} variant={draw === k ? "primary" : "secondary"} aria-pressed={draw === k}
                onClick={() => onDraw(draw === k ? null : k)}>{label}</Button>
            </li>
          ))}
        </ul>
      </section>
      {ghost && (
        <div aria-hidden className="pointer-events-none fixed z-50 -translate-x-1/2 -translate-y-full rounded-md border border-accent bg-accent-soft px-2 py-1 text-sm text-ink shadow-pop"
          style={{ left: ghost.x, top: ghost.y - 24 }}>{ghost.name}</div>
      )}
    </div>
  );
}
