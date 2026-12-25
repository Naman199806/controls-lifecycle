"use client";
/** One machine on the map: its footprint coloured by state, pressed to see its card (brief 340). Its words are in the
 *  labels drawn over the map, which never cover each other; here they are for a screen reader. On a floor TV it is only
 *  a picture. */
import type { CSSProperties } from "react";
import { cx } from "@/components/ui/primitives";
import type { Mark } from "../map-overlays/types";
import type { Box } from "./geometry";
import { MAP_STATES, type MachineStatus } from "./state";

export function machineSentence(name: string, status: MachineStatus, constraint: boolean): string {
  return `${name}: ${MAP_STATES[status.state].label}${status.reason ? `, ${status.reason}` : ""}${constraint ? ", holding the line back" : ""}`;
}

export function MachineBox({ machineId, name, status, constraint, selected, box, onSelect, onFocus, marks }: {
  machineId: string; name: string; status: MachineStatus; constraint: boolean; selected: boolean; box: Box;
  /** Absent on a floor TV. */
  onSelect?: (machineId: string) => void;
  onFocus?: () => void; marks?: ReadonlyArray<Mark>;
}) {
  const s = MAP_STATES[status.state];
  const sentence = [machineSentence(name, status, constraint), ...(marks ?? []).map((m) => m.text)].join(", ");
  const style: CSSProperties = { left: box.x, top: box.y, width: box.w, height: box.h };
  return (
    <div role="group" aria-label={sentence} data-machine={machineId} data-state={status.state}
      data-constraint={constraint || undefined} data-selected={selected || undefined} style={style} onFocus={onFocus}
      className={cx("absolute flex items-center justify-center overflow-hidden rounded-md border-2 text-xs", s.box,
        constraint && "ring-2 ring-accent ring-offset-1", selected && "outline-3 outline-offset-2 outline-accent")}>
      <span aria-hidden className={cx("font-semibold", s.pill)}>{s.glyph}</span>
      {onSelect
        ? <button type="button" aria-label={`Machine card: ${name}`} onClick={() => onSelect(machineId)}
            className="absolute inset-0 cursor-pointer rounded-md focus-visible:outline-2 focus-visible:outline-focus">
            <span className="sr-only">{sentence}</span>
          </button>
        : <span className="sr-only">{sentence}</span>}
    </div>
  );
}
