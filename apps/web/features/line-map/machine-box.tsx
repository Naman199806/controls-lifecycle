"use client";
/** One machine on the map: its footprint coloured and worded by state, the stop reason on it, and the machine card
 *  (brief 309) on hover, tap and keyboard. A mouse click goes to the machine page. On a floor TV it is only a picture. */
import { useRef, type CSSProperties } from "react";
import { cx } from "@/components/ui/primitives";
import { MachineCard } from "../machine-card";
import { MarkChips } from "../map-overlays/controls";
import type { Mark } from "../map-overlays/types";
import type { Box } from "./geometry";
import { MAP_STATES, type MachineStatus } from "./state";

export function machineSentence(name: string, status: MachineStatus, constraint: boolean): string {
  return `${name}: ${MAP_STATES[status.state].label}${status.reason ? `, ${status.reason}` : ""}${constraint ? ", holding the line back" : ""}`;
}

/** A mouse click goes to the machine page; tap and keyboard fall through to the card, which links to it. */
export function useClickThrough(machineId: string) {
  const pointer = useRef("");
  return {
    onPointerDownCapture: (e: React.PointerEvent) => { pointer.current = e.pointerType; },
    onClickCapture: (e: React.MouseEvent) => {
      // detail is 0 for Enter and Space: the keyboard opens the card.
      if (pointer.current !== "mouse" || e.detail === 0) return;
      e.preventDefault();
      e.stopPropagation();
      openMachine(machineId);
    },
  };
}

export function openMachine(machineId: string) {
  // A full page load on purpose: router.push here was sometimes dropped after the card had prefetched and closed.
  // eslint-disable-next-line @next/next/no-location-assign-relative-destination
  window.location.assign(`/machines/${encodeURIComponent(machineId)}`);
}

export function MachineBox({ machineId, name, status, constraint, box, kiosk, onFocus, marks }: {
  machineId: string; name: string; status: MachineStatus; constraint: boolean; box: Box; kiosk: boolean; onFocus?: () => void; marks?: ReadonlyArray<Mark>;
}) {
  const clickThrough = useClickThrough(machineId);
  const s = MAP_STATES[status.state];
  const label = [machineSentence(name, status, constraint), ...(marks ?? []).map((m) => m.text)].join(", ");
  const style: CSSProperties = { left: box.x, top: box.y, width: box.w, height: box.h };
  return (
    <div role="group" aria-label={label} data-machine={machineId} data-state={status.state}
      data-constraint={constraint || undefined} style={style} onFocus={onFocus}
      className={cx("absolute rounded-md border-2 text-xs", s.box, constraint && "ring-2 ring-accent ring-offset-1")}>
      <div aria-hidden className="pointer-events-none flex h-full flex-col items-center justify-center gap-0.5 overflow-hidden px-1 text-center leading-tight">
        <span className="max-w-full truncate font-semibold text-ink">{name}</span>
        <span className={cx("max-w-full truncate font-semibold", s.pill)}>{s.glyph} {s.label}</span>
        {status.reason && <span data-reason className="line-clamp-2 max-w-full break-words text-ink">{status.reason}</span>}
      </div>
      {constraint && (
        <span aria-hidden className="pointer-events-none absolute bottom-full left-1/2 mb-1 -translate-x-1/2 whitespace-nowrap rounded bg-accent px-1.5 py-0.5 font-semibold text-accent-ink">
          Holding the line back
        </span>
      )}
      {!!marks?.length && <MarkChips marks={marks} className="pointer-events-none absolute left-1/2 top-full z-10 mt-1 -translate-x-1/2" />}
      {!kiosk && (
        <div className="absolute inset-0" {...clickThrough}>
          <MachineCard machineId={machineId} name={name} className="block h-full w-full cursor-pointer rounded-md">
            <span className="sr-only">{machineSentence(name, status, constraint)}</span>
          </MachineCard>
        </div>
      )}
    </div>
  );
}
