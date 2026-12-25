"use client";
/** The line as a list, in flow order, with the same states as the map: what phones get, and where machines that are not
 *  on the drawing appear. */
import Link from "next/link";
import { Card, cx } from "@/components/ui/primitives";
import { MachineCard } from "../machine-card";
import { MarkChips } from "../map-overlays/controls";
import type { Marks } from "../map-overlays/types";
import { MAP_STATES, statusOf } from "./state";
import type { LiveMachine } from "../live/types";

export function MapList({ machines, constraintId, label, links = true, marks, onSelect }: {
  machines: ReadonlyArray<{ id: string; name: string; live: LiveMachine | undefined; buffer?: string | null }>;
  constraintId: string | null; label: string; links?: boolean; marks?: Marks;
  /** With this, "Machine card" shows the card on the page (brief 340) instead of a popover. */
  onSelect?: (machineId: string) => void;
}) {
  return (
    <ol aria-label={label} className="space-y-2">
      {machines.map((m) => {
        const status = statusOf(m.live);
        const s = MAP_STATES[status.state];
        return (
          <li key={m.id}>
            <Card data-machine={m.id} data-state={status.state} data-constraint={m.id === constraintId || undefined}
              className={cx("border-2 px-3 py-2", s.box)}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                {links
                  ? <Link href={`/machines/${encodeURIComponent(m.id)}`} className="min-w-0 break-words text-sm font-semibold text-ink underline underline-offset-2">{m.name}</Link>
                  : <span className="min-w-0 break-words text-sm font-semibold text-ink">{m.name}</span>}
                <span className={cx("text-sm font-semibold", s.pill)}><span aria-hidden>{s.glyph} </span>{s.label}</span>
              </div>
              {status.reason && <p className="mt-1 text-sm text-ink">{status.reason}</p>}
              {m.id === constraintId && <p className="mt-1 text-sm font-semibold text-accent-strong">Holding the line back</p>}
              {m.buffer && <p className="mt-1 text-xs text-ink-muted">After it: {m.buffer}</p>}
              {!!marks?.get(m.id)?.length && <MarkChips marks={marks.get(m.id)!} className="mt-1 !items-start" />}
              {links && onSelect && (
                <button type="button" aria-label={`Machine card: ${m.name}`} onClick={() => onSelect(m.id)}
                  className="mt-1 block min-h-11 text-sm font-medium text-ink underline underline-offset-2">
                  Machine card
                </button>
              )}
              {links && !onSelect && (
                <MachineCard machineId={m.id} name={m.name} side="bottom" className="mt-1 min-h-11 text-sm font-medium text-ink underline underline-offset-2">
                  Machine card
                </MachineCard>
              )}
            </Card>
          </li>
        );
      })}
    </ol>
  );
}
