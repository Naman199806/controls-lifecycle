"use client";
/** What both line maps (2D, brief 310; 3D, brief 312) read and derive: the line, its published layout, the live states
 *  and the machine holding the line back. Read-only. */
import { useRef } from "react";
import { API_CONFIGURED } from "@/lib/api";
import { POLL_MS } from "../live/logic";
import { usePoll } from "../live/use-poll";
import { getLine, getPlant, listMachines } from "../plants/api";
import { useLoad } from "../plants/use-load";
import { getLayout, getMapLive } from "./api";
import { sampleMachines } from "./mock";
import { machineOffsets } from "../source-clock/logic";
import { useClocks } from "../source-clock/use-clocks";
import { constraintOf, orderInDoubt, trackActive } from "./state";

/** A publish reaches people with the map open this soon (brief 353); the place they are at is in the address. */
const LAYOUT_POLL_MS = 30_000;

/** `sample`: offline build only, draw that many made-up machines (0: the line's own sample machines). */
export function useLineMap(id: string, sample: number) {
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    const machines = API_CONFIGURED ? [] : sample ? sampleMachines(sample) : await listMachines(id);
    return { line, plant: await getPlant(line.plant_id), machines };
  }, [id, sample]);
  const lineName = ctx.data?.line.name ?? "";
  const mock = ctx.data?.machines ?? [];
  const ready = !!lineName;

  const layout = usePoll(async () => (ready ? { ...(await getLayout(id, mock, sample)), at: performance.now() } : null),
    LAYOUT_POLL_MS, [id, ready, mock.length]);
  const active = useRef(new Map<string, number>());
  const live = usePoll(async () => {
    if (!ready) return null;
    const data = await getMapLive(id, lineName, mock);
    active.current = trackActive(active.current, data.machines);
    return { data, constraintId: constraintOf(active.current, data.machines), active: active.current };
  }, POLL_MS, [id, ready, mock.length]);

  // Two starts closer together than their clocks differ: no machine is named, and the page says why (brief 366).
  const { clocks } = useClocks({ lineId: id });
  const order = live.data ? orderInDoubt(live.data.active, machineOffsets(clocks)) : null;
  const said = order && live.data ? { ...live, data: { ...live.data, constraintId: null } } : live;

  return { ctx, lineName, mock, layout, live: said, order, error: ctx.error ?? live.error ?? layout.error };
}

/** Offline build only: ?sample=60 draws that many made-up machines (speed and layout checks). */
export const sampleCount = (value: string | null) => (API_CONFIGURED ? 0 : Math.min(200, Math.max(0, Number(value) || 0)));
