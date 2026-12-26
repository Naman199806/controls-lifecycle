/** What may move in the 3D view (brief 341), and why not when it may not. Pure, no three.js.
 *  A belt moves at the rate its feeding machine's good counter measured; where that reading is missing or old there is no
 *  rate, and the reason is said. Nothing is estimated. */
import { bufferFill, linkPath, type Point } from "../line-map/geometry";
import { statusOf } from "../line-map/state";
import type { Layout } from "../line-map/types";
import type { LiveMachine } from "../live/types";
import { replayEnd, waitingKind } from "../map-overlays/replay";
import type { Replay } from "../map-overlays/types";

export interface MotionLevel { name: string; unit: string | null; points: ReadonlyArray<{ ts: string; value: number }> }
export interface MotionMachine {
  id: string;
  name: string;
  counter: boolean;
  last_count_at: string | null;
  silent: "quiet" | "down" | "waiting" | null;
  silent_since: string | null;
  running: boolean | null;
  /** A count older than this no longer says how fast the machine is going. */
  old_after_seconds: number;
  steps: ReadonlyArray<{ start: string; end: string; per_min: number | null }>;
  levels: ReadonlyArray<MotionLevel>;
}

export type Why = "no_counter" | "no_reading" | "old" | "quiet" | "down" | "waiting" | "unmeasured" | "stopped" | "no_parts";
export type Rate = { perMin: number; why?: undefined; since?: undefined } | { perMin: null; why: Why; since?: number };

/** Buffer levels older than this are not drawn (the shift replay's own limit). */
export const LEVEL_FRESH_MS = 10 * 60_000;

/** The parts a minute a machine is making at `t`, from its readings. `live` is the machine's state on the map. */
export function rateAt(m: MotionMachine | undefined, t: number, live?: LiveMachine): Rate {
  if (!m?.counter) return { perMin: null, why: "no_counter" };
  if (m.silent) return { perMin: null, why: m.silent, since: m.silent_since ? Date.parse(m.silent_since) : undefined };
  const state = live ? statusOf(live).state : "nodata";
  if (m.running === false || (state !== "running" && state !== "nodata")) return { perMin: null, why: "stopped" };
  const old = m.old_after_seconds * 1000;
  const first = m.steps[0], last = m.steps[m.steps.length - 1];
  if (!first) {
    const seen = m.last_count_at ? Date.parse(m.last_count_at) : null;
    return seen != null && t - seen > old ? { perMin: null, why: "old", since: seen } : { perMin: null, why: "no_reading" };
  }
  const end = Date.parse(last.end);
  if (t > end + old) return { perMin: null, why: "old", since: end };
  const step = t >= end ? last : m.steps.find((s) => Date.parse(s.start) <= t && t < Date.parse(s.end));
  if (!step) return { perMin: null, why: t < Date.parse(first.start) ? "no_reading" : "unmeasured" };
  if (step.per_min == null) return { perMin: null, why: "unmeasured" };
  return step.per_min > 0 ? { perMin: step.per_min } : { perMin: null, why: "no_parts" };
}

export function whyWords(r: Extract<Rate, { perMin: null }>, clock: (ms: number) => string): string {
  const since = r.since == null ? "" : ` since ${clock(r.since)}`;
  switch (r.why) {
    case "no_counter": return "no good-part counter mapped";
    case "no_reading": return "no count read yet";
    case "old": return `no count${since}`;
    case "quiet": return `connected, no new values${since}`;
    case "down": return `connection down${since}`;
    case "waiting": return "connection not set up on the plant PC yet";
    case "unmeasured": return "the count could not be measured here";
    case "stopped": return "not running";
    case "no_parts": return "no part counted";
  }
}

export interface Belt {
  linkId: string;
  /** The machine that feeds it and the one that takes from it, through any conveyors between. */
  from: string | null;
  to: string | null;
  /** In metres. */
  path: Point[];
  length: number;
  capacity: number | null;
}

export function beltsOf(layout: Pick<Layout, "items" | "links">): Belt[] {
  const items = new Map(layout.items.map((i) => [i.id, i]));
  const product = layout.links.filter((l) => l.kind === "product");
  const machineAt = (itemId: string, upstream: boolean): string | null => {
    const seen = new Set<string>();
    let at: string | undefined = itemId;
    while (at && !seen.has(at)) {
      seen.add(at);
      const id = items.get(at)?.machine_id;
      if (id) return id;
      const next: (typeof product)[number] | undefined = product.find((l) => (upstream ? l.to_item : l.from_item) === at);
      at = next && (upstream ? next.from_item : next.to_item);
    }
    return null;
  };
  return product.flatMap((link) => {
    const found = linkPath(link, items);
    if (!found) return [];
    const path = found.map(([x, y]) => [x / 1000, y / 1000] as Point);
    const length = path.slice(1).reduce((sum, b, i) => sum + Math.hypot(b[0] - path[i][0], b[1] - path[i][1]), 0);
    return [{ linkId: link.id, from: machineAt(link.from_item, true), to: machineAt(link.to_item, false), path, length, capacity: link.buffer_units }];
  });
}

export interface BeltFlow extends Belt {
  /** moving: at the feeder's rate. still: product stands. empty: a signal says there is none. unknown: no signal. */
  state: "moving" | "still" | "empty" | "unknown";
  perMin: number;
  rate: Rate;
  /** Share of the buffer that is filled, from a fresh level; else null. */
  share: number | null;
  level: "fresh" | "old" | "none";
}
export interface Flow { belts: BeltFlow[]; rates: Map<string, Rate> }

/** The newest level at `t` of each parameter, only if fresh, and whether an older one was found. */
function levelsAt(m: MotionMachine | undefined, t: number): { fresh: LiveMachine["parameters"]; old: boolean } {
  const fresh: LiveMachine["parameters"] = [];
  let old = false;
  for (const level of m?.levels ?? []) {
    let value: { ts: string; value: number } | undefined;
    for (const p of level.points) { if (Date.parse(p.ts) > t) break; value = p; }
    if (!value) continue;
    if (t - Date.parse(value.ts) > LEVEL_FRESH_MS) { old = true; continue; }
    fresh.push({ id: level.name, name: level.name, unit: level.unit, status: "in_control", lsl: null, usl: null, last_value: value.value, last_ts: value.ts, values: [] });
  }
  return { fresh, old };
}

export function flowOf(belts: ReadonlyArray<Belt>, motion: ReadonlyMap<string, MotionMachine>, live: ReadonlyMap<string, LiveMachine>, t: number): Flow {
  const rates = new Map<string, Rate>();
  const rate = (id: string) => rates.get(id) ?? rates.set(id, rateAt(motion.get(id), t, live.get(id))).get(id)!;
  return {
    rates,
    belts: belts.map((belt) => {
      const feeder: Rate = belt.from ? rate(belt.from) : { perMin: null, why: "no_counter" };
      // The level of either end, by the 2D map's own rule.
      const ends = [belt.from, belt.to].map((id) => levelsAt(id ? motion.get(id) : undefined, t));
      const as = (i: number) => ({ stale: false, parameters: ends[i].fresh }) as unknown as LiveMachine;
      const share = bufferFill(belt.capacity, as(0), as(1))?.share ?? null;
      const starved = belt.to != null && statusOf(live.get(belt.to)).state === "starved";
      const known = feeder.perMin != null || feeder.why === "stopped" || feeder.why === "no_parts";
      const state: BeltFlow["state"] = share === 0 || starved ? "empty" : feeder.perMin != null ? "moving" : known ? "still" : "unknown";
      return {
        ...belt, state, perMin: state === "moving" ? feeder.perMin! : 0, rate: feeder, share,
        level: share != null ? "fresh" : ends.some((e) => e.old) ? "old" : "none",
      };
    }),
  };
}

/** Shapes on the belts: how far apart (metres), and the most there are on a line. */
export const SPACING_M = 0.9;
export const MAX_ITEMS = 600;
/** More shapes than this passing a point each second would blur into standing or running backwards. */
const MAX_PER_SECOND = 2.5;
const EACH = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000];

export const spacingFor = (totalMetres: number) => Math.max(SPACING_M, totalMetres / (MAX_ITEMS - 100));

/** How many products one shape stands for, for the fastest belt at this replay speed. */
export const perItem = (perMin: number, speed: number) => EACH.find((k) => (perMin * speed) / 60 / k <= MAX_PER_SECOND) ?? EACH[EACH.length - 1];

/** Metres a belt moves in `seconds` of screen time: `perMin` products of plant time, `speed` times as fast. */
export const advance = (perMin: number, speed: number, each: number, spacing: number, seconds: number) =>
  ((perMin * speed) / 60 / each) * spacing * seconds;

/** Where the shapes are along a belt, in metres from its start. */
export function itemsOn(length: number, spacing: number, phase: number): number[] {
  const out: number[] = [];
  for (let at = phase % spacing; at < length; at += spacing) out.push(at);
  return out;
}

/** A machine's own stops: waiting for a neighbour is the neighbour's stop. */
const ownStops = (replay: Replay) => replay.machines
  .flatMap((m) => m.stops.filter((s) => !waitingKind(s)).map((s) => ({ id: m.id, name: m.name, stop: s, at: Date.parse(s.started_at) })))
  .sort((a, b) => a.at - b.at);

export function nextStop(replay: Replay, t: number) {
  return ownStops(replay).find((s) => s.at > t && s.at < replayEnd(replay)) ?? null;
}

export interface Spread {
  id: string;
  name: string;
  reason: string | null;
  at: number;
  until: number;
  waited: { id: string; name: string; kind: "starved" | "blocked"; at: number; afterSeconds: number }[];
}
export const SPREAD_RULE = "Machines whose stored stop says starved or blocked and began while this stop lasted, in the order they began. It shows timing, not proof of cause.";

/** The newest own stop that had started by `t` and who waited during it. */
export function spreadOf(replay: Replay, t: number): Spread | null {
  const root = ownStops(replay).filter((s) => s.at <= t && !s.stop.planned).pop();
  if (!root) return null;
  const until = root.stop.ended_at ? Date.parse(root.stop.ended_at) : replayEnd(replay);
  const waited = replay.machines.flatMap((m) => {
    if (m.id === root.id) return [];
    const first = m.stops.find((s) => waitingKind(s) && Date.parse(s.started_at) >= root.at && Date.parse(s.started_at) < until);
    if (!first) return [];
    const at = Date.parse(first.started_at);
    return [{ id: m.id, name: m.name, kind: waitingKind(first)!, at, afterSeconds: Math.round((at - root.at) / 1000) }];
  }).sort((a, b) => a.at - b.at);
  return { id: root.id, name: root.name, reason: root.stop.reason_text ?? root.stop.reason_code, at: root.at, until, waited };
}
