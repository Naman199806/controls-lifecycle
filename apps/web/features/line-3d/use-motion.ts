"use client";
/** What moves on the 3D view now or at the replay's moment (brief 341): the readings, asked for again while the page is
 *  open, and judged for age every few seconds, so motion stops by itself when they stop arriving. */
import { useEffect, useMemo, useState, useSyncExternalStore } from "react";
import type { Layout } from "../line-map/types";
import { usePoll } from "../live/use-poll";
import type { LiveMachine } from "../live/types";
import type { MapOverlays } from "../map-overlays/use-overlays";
import { beltsOf, flowOf, type Flow } from "./motion";
import { getMotion } from "./motion-api";
import type { Moving } from "./stage";

const LIVE_MS = 10_000;
const REPLAY_MS = 60_000;
const AGE_MS = 2_000;

const reducedQuery = () => window.matchMedia("(prefers-reduced-motion: reduce)");
const useReducedMotion = () => useSyncExternalStore(
  (changed) => { const q = reducedQuery(); q.addEventListener("change", changed); return () => q.removeEventListener("change", changed); },
  () => reducedQuery().matches, () => false);

export interface MotionView {
  moving: Moving | null;
  flow: Flow | null;
  /** Why everything stands, when it is not the readings. */
  held: "paused" | "reduced" | "weak" | "replay" | null;
  paused: boolean;
  setPaused: (on: boolean) => void;
  speed: number;
  /** The plant's clock for the words. */
  tz: string | undefined;
  error: unknown;
  names: ReadonlyMap<string, string>;
  lineId: string;
  /** The start of the shift being replayed; null live. */
  replayFrom: string | null;
}

export function useMotion({ lineId, layout, machines, overlays, mockMachines, weak }: {
  lineId: string; layout: Layout | null; machines: ReadonlyArray<LiveMachine> | undefined; overlays: MapOverlays;
  mockMachines: ReadonlyArray<{ id: string; name: string }>; weak: boolean;
}): MotionView {
  const replay = overlays.replaying ? overlays.replay : null;
  const key = overlays.replaying ? replay?.shift?.start ?? "loading" : "live";
  const read = usePoll(async () => (!machines || key === "loading" ? null : { key, data: await getMotion(lineId, replay, mockMachines) }),
    overlays.replaying ? REPLAY_MS : LIVE_MS, [lineId, key, !machines, mockMachines.length]);
  const reduced = useReducedMotion();
  const [paused, setPaused] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), AGE_MS);
    return () => clearInterval(timer);
  }, []);

  // A read for another shift is never drawn under this one.
  const data = read.data?.key === key ? read.data.data : null;
  const belts = useMemo(() => (layout ? beltsOf(layout) : []), [layout]);
  // The plant's own time goes on from the server's clock, so a wrong clock on this device ages nothing.
  const t = overlays.replaying ? overlays.t : data ? Date.parse(data.as_of) + Math.max(0, now - (read.updatedAt ?? now)) : 0;
  const flow = useMemo(() => (data && machines
    ? flowOf(belts, new Map(data.machines.map((m) => [m.id, m])), new Map(machines.map((m) => [m.id, m])), t)
    : null), [data, belts, machines, t]);
  const held = weak ? "weak" : reduced ? "reduced" : paused ? "paused" : overlays.replaying && !overlays.playing ? "replay" : null;
  const speed = overlays.replaying ? overlays.speed : 1;
  const moving = useMemo(() => (flow ? { belts: flow.belts, speed, animate: held == null } : null), [flow, speed, held]);
  return {
    moving, flow, held, paused, setPaused, speed, tz: replay?.tz, error: read.error,
    lineId, replayFrom: replay?.shift?.start ?? null,
    names: new Map((machines ?? []).map((m) => [m.id, m.name])),
  };
}
