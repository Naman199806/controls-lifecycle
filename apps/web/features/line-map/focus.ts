/** Pure: who needs help first, which machines are labelled and where the labels go so none covers another, and the
 *  place on the line kept in the address (brief 340). Both line maps use it. */
import type { MapState } from "./state";

export type Group = "stopped" | "waiting" | "running" | "nodata";

export const groupOf = (state: MapState | undefined): Group =>
  state === "stopped" || state === "faulted" ? "stopped"
    : state === "starved" || state === "blocked" || state === "idle" ? "waiting"
      : state === "running" ? "running" : "nodata";

type States = ReadonlyMap<string, MapState>;

export interface Summary extends Record<Group, number> { total: number; text: string }

export function summarise(machineIds: ReadonlyArray<string>, states: States): Summary {
  const n = { stopped: 0, waiting: 0, running: 0, nodata: 0 };
  for (const id of machineIds) n[groupOf(states.get(id))]++;
  const parts = [n.stopped && `${n.stopped} stopped`, n.waiting && `${n.waiting} waiting`, n.nodata && `${n.nodata} no data`].filter(Boolean);
  if (parts.length === 1 && n.nodata && n.running) parts.unshift(`${n.running} running`);
  return { ...n, total: machineIds.length, text: parts.join(", ") || `All ${machineIds.length} running` };
}

/** The stopped and faulted machines, the longest stopped first; flow order breaks a tie. */
export function attention(order: ReadonlyArray<string>, states: States, since: ReadonlyMap<string, string | null>): string[] {
  const at = (id: string) => Date.parse(since.get(id) ?? "") || Infinity;
  return order.filter((id) => groupOf(states.get(id)) === "stopped").sort((a, b) => at(a) - at(b) || 0);
}

export function nextProblem(list: ReadonlyArray<string>, current: string | null): string | null {
  return list.length ? list[(list.indexOf(current ?? "") + 1) % list.length] : null;
}

/** Lower is placed first: the chosen machine, stopped, holding back, area names, waiting, the others. */
export const PRIORITY = { selected: -1, stopped: 0, holding: 1, area: 2, waiting: 3, other: 4, buffer: 5 } as const;

/** The machines that get a label, each with its priority. The whole line of a line with areas labels only the stopped
 *  ones and the one holding the line back; an area (or a line without areas) labels its machines; a phone labels only
 *  stopped machines. */
export function labelled({ order, states, constraintId, areaIds, areas, selected, phone }: {
  order: ReadonlyArray<string>; states: States; constraintId: string | null;
  /** The machines of the area in view, or null on the whole line. */
  areaIds: ReadonlyArray<string> | null;
  /** The line is split into areas. */
  areas: boolean; selected: string | null; phone: boolean;
}): Map<string, number> {
  const inView = areaIds ? new Set(areaIds) : null;
  return new Map(order.flatMap((id): [string, number][] => {
    const group = groupOf(states.get(id));
    const priority = id === selected ? PRIORITY.selected : group === "stopped" ? PRIORITY.stopped
      : id === constraintId ? PRIORITY.holding : group === "waiting" ? PRIORITY.waiting : PRIORITY.other;
    const shown = phone ? group === "stopped"
      : inView ? inView.has(id)
        : !areas || priority <= PRIORITY.holding;
    return shown ? [[id, priority]] : [];
  }));
}

export interface Box { left: number; top: number; w: number; h: number }
/** `x` is the label's middle and `y` its bottom edge, in px of the picture. */
export interface LabelItem { key: string; x: number; y: number; w: number; h: number; priority: number }

const GAP = 2;
const EDGE = 4;

/** Places labels so that none covers another or anything in `keepClear`: the most urgent first, each at its spot or a
 *  step or two above or below it. One that fits nowhere is left out (the list still has it). */
export function placeLabels(items: ReadonlyArray<LabelItem>, frame: { width: number; height: number },
  keepClear: ReadonlyArray<Box> = [],
  /** The places tried, in label heights from the spot: the 3D view tries every one above before going below. */
  rungs: ReadonlyArray<number> = [0, -1, 1, -2]): Map<string, { left: number; top: number }> {
  const taken: Box[] = [...keepClear];
  const out = new Map<string, { left: number; top: number }>();
  for (const item of [...items].sort((a, b) => a.priority - b.priority || b.y - a.y || a.x - b.x)) {
    const { w, h } = item;
    if (item.x < -w / 2 || item.x > frame.width + w / 2 || item.y < 0 || item.y - h > frame.height) continue;
    const left = Math.round(Math.max(EDGE, Math.min(frame.width - w - EDGE, item.x - w / 2)));
    const step = h + GAP + 1;
    for (const dy of rungs.map((r) => r * step)) {
      const top = Math.round(Math.max(EDGE, Math.min(frame.height - h - EDGE, item.y - h + dy)));
      const free = taken.every((o) => left + w + GAP <= o.left || o.left + o.w + GAP <= left || top + h + GAP <= o.top || o.top + o.h + GAP <= top);
      if (!free || left < 0 || top < 0) continue;
      taken.push({ left, top, w, h });
      out.set(item.key, { left, top });
      break;
    }
  }
  return out;
}

export interface Place { area: string | null; machine: string | null }

export const readPlace = (query: { get(name: string): string | null }): Place => ({ area: query.get("area"), machine: query.get("machine") });

/** The address of a place: the other parts of the query stay. */
export function placeHref(path: string, query: string, place: Place): string {
  const next = new URLSearchParams(query);
  for (const key of ["area", "machine"] as const) {
    if (place[key]) next.set(key, place[key]!);
    else next.delete(key);
  }
  const text = next.toString();
  return text ? `${path}?${text}` : path;
}
