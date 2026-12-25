/** The words of a label on either map, and of an area's name on the whole line. State is a word and a glyph, never colour
 *  alone; a machine with no data is faded and dashed, so it never reads as running. */
import { cx } from "@/components/ui/primitives";
import { MarkChips } from "../map-overlays/controls";
import type { Mark } from "../map-overlays/types";
import { groupOf, type Group, type Summary } from "./focus";
import { MAP_STATES, type MachineStatus } from "./state";

export const GROUP_TEXT: Record<Group, string> = {
  stopped: "text-status-eol", waiting: "text-info", running: "text-ink-muted", nodata: "text-status-unknown",
};

export const minutesIn = (since: string | null, nowMs: number): number | null =>
  since ? Math.max(0, Math.floor((nowMs - Date.parse(since)) / 60_000)) : null;

export function MachineWords({ name, status, constraint, marks, minutes }: {
  name: string; status: MachineStatus; constraint: boolean; marks?: ReadonlyArray<Mark>; minutes: number | null;
}) {
  const s = MAP_STATES[status.state];
  const stopped = groupOf(status.state) === "stopped";
  return (
    <div className={cx("flex flex-col items-center rounded-md border-2 px-1.5 py-0.5 text-center text-xs leading-tight", s.box, status.state === "nodata" && "opacity-75")}>
      <span className="line-clamp-2 max-w-full break-words font-semibold text-ink">{name}</span>
      <span className={cx("font-semibold", s.pill)}>{s.glyph} {s.label}{stopped && minutes != null ? ` ${minutes} min` : ""}</span>
      {status.reason && <span data-reason className="line-clamp-2 max-w-full break-words text-ink">{status.reason}</span>}
      {constraint && <span className="rounded bg-accent px-1 font-semibold text-accent-ink">Holding the line back</span>}
      {!!marks?.length && <MarkChips marks={marks} className="pointer-events-none" />}
    </div>
  );
}

export function AreaWords({ name, summary }: { name: string; summary: Summary }) {
  return (
    <span className="flex flex-col items-center rounded-md bg-ink px-2 py-1 text-center text-xs leading-tight text-surface">
      <span className="max-w-full truncate font-semibold">{name}</span>
      <span>{summary.text}</span>
    </span>
  );
}
