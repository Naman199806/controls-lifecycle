"use client";
/** The strip under the picture (brief 340): every machine as a bar in flow order, by area. The state is told by the
 *  bar's shape as well as its colour; with no data a bar is an empty dashed outline, never like a running one. */
import { cx } from "@/components/ui/primitives";
import type { Area } from "./areas";
import { groupOf, summarise, type Group } from "./focus";
import { GROUP_TEXT } from "./label-body";
import { MAP_STATES, type MapState } from "./state";

const BAR: Record<Group, string> = {
  stopped: "h-5 bg-status-eol",
  waiting: "h-3.5 border-2 border-info bg-info-soft",
  running: "h-2 bg-success",
  nodata: "h-2 border border-dashed border-line-strong",
};

export function Ticks({ machineIds, states, constraintId, names }: {
  machineIds: ReadonlyArray<string>; states: ReadonlyMap<string, MapState>; constraintId: string | null; names: ReadonlyMap<string, string>;
}) {
  return (
    <span aria-hidden className="my-1.5 flex h-7 items-end gap-px">
      {machineIds.map((id) => {
        const state = states.get(id) ?? "nodata";
        return (
          <span key={id} className="flex min-w-0 flex-1 flex-col items-center gap-0.5" title={`${names.get(id)}: ${MAP_STATES[state].label}`}>
            {id === constraintId && <span data-holding className="size-1.5 shrink-0 rotate-45 bg-accent" />}
            <span data-tick={groupOf(state)} className={cx("w-full rounded-sm", BAR[groupOf(state)])} />
          </span>
        );
      })}
    </span>
  );
}

const worst = (s: ReturnType<typeof summarise>): Group => (s.stopped ? "stopped" : s.waiting ? "waiting" : s.nodata ? "nodata" : "running");

export function Strip({ order, areas, states, constraintId, names, current, onArea }: {
  order: ReadonlyArray<string>; areas: ReadonlyArray<Area>; states: ReadonlyMap<string, MapState>; constraintId: string | null;
  names: ReadonlyMap<string, string>; current: string | null;
  /** Absent on a floor TV: nothing to press. */
  onArea?: (areaId: string) => void;
}) {
  const block = (name: string, ids: ReadonlyArray<string>) => {
    const s = summarise(ids, states);
    return (
      <>
        <span className="block truncate text-sm font-semibold text-ink">{name}</span>
        <Ticks machineIds={ids} states={states} constraintId={constraintId} names={names} />
        <span className={cx("block text-xs", GROUP_TEXT[worst(s)])}>{s.text}</span>
      </>
    );
  };
  if (!areas.length) return <div data-strip className="mt-3 rounded-lg border border-line bg-surface px-3 py-2">{block("The whole line", order)}</div>;
  return (
    <ul data-strip aria-label="Areas of the line, in the order product flows" className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-4">
      {areas.map((a) => (
        <li key={a.id} data-area={a.id} className="min-w-0">
          {onArea
            ? <button type="button" aria-pressed={current === a.id} onClick={() => onArea(a.id)}
                className={cx("block h-full w-full rounded-lg border bg-surface px-3 py-2 text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus",
                  current === a.id ? "border-accent ring-1 ring-accent" : "border-line hover:bg-surface-sunken")}>
                {block(a.name, a.machine_ids)}
              </button>
            : <div className="h-full rounded-lg border border-line bg-surface px-3 py-2">{block(a.name, a.machine_ids)}</div>}
        </li>
      ))}
    </ul>
  );
}
