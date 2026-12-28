"use client";
/** State of the overlays and the shift replay for one line (brief 313), for any view of the line. A view draws
 *  `marks` on its machines and, while `frame` is set, draws that past moment instead of the live line. */
import { useEffect, useMemo, useState } from "react";
import { usePoll } from "../live/use-poll";
import { getPmTasks, getReplay, getSignals } from "./api";
import { machineOffsets } from "../source-clock/logic";
import { useClocks } from "../source-clock/use-clocks";
import { combine, constraintMarks, healthMarks, heatMarks, pmMarks } from "./overlays";
import { constraintAt, constraintTimeline, frameAt, replayEnd, type SPEEDS } from "./replay";
import type { OverlayId } from "./types";

type Machines = ReadonlyArray<{ id: string; name: string }>;
export type Speed = (typeof SPEEDS)[number];
const TICK_MS = 250;
const REFRESH_MS = 60_000;

export function useMapOverlays(lineId: string, machineIds: ReadonlyArray<string>, mockMachines: Machines) {
  const [on, setOn] = useState<ReadonlySet<OverlayId>>(new Set());
  const [replaying, setReplaying] = useState(false);
  const [start, setStart] = useState<string | null>(null);
  const [at, setAt] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<Speed>(60);

  const needHistory = replaying || on.has("heat") || on.has("constraint");
  const wanted = replaying ? start : null;
  // Each read says which request it answers, so an earlier shift is never drawn under a newly chosen one.
  const history = usePoll(async () => (needHistory ? { wanted, replay: await getReplay(lineId, wanted, mockMachines) } : null),
    REFRESH_MS, [lineId, needHistory, wanted, mockMachines.length]);
  const tasks = usePoll(async () => (on.has("pm") ? { rows: await getPmTasks(lineId, mockMachines), at: Date.now() } : null),
    REFRESH_MS, [lineId, on.has("pm"), mockMachines.length]);
  const signals = usePoll(async () => (on.has("health") ? { rows: await getSignals(lineId, mockMachines) } : null),
    REFRESH_MS, [lineId, on.has("health"), mockMachines.length]);

  const replay = needHistory && history.data?.wanted === wanted ? history.data.replay : null;
  const shiftStart = replay?.shift ? Date.parse(replay.shift.start) : 0;
  const end = replay ? replayEnd(replay) : 0;
  const t = replaying ? Math.min(end, Math.max(shiftStart, at ?? shiftStart)) : end;

  useEffect(() => {
    if (!playing || !replaying || !end) return;
    let last = Date.now();
    const timer = setInterval(() => {
      const now = Date.now(), moved = (now - last) * speed;
      last = now;
      setAt((v) => Math.min(end, Math.max(shiftStart, v ?? shiftStart) + moved));
    }, TICK_MS);
    return () => clearInterval(timer);
  }, [playing, replaying, speed, shiftStart, end]);

  const { clocks } = useClocks({ lineId });
  const timeline = useMemo(() => (replay ? constraintTimeline(replay, machineOffsets(clocks)) : []), [replay, clocks]);
  const frame = replaying && replay?.shift ? { machines: frameAt(replay, t), constraintId: constraintAt(timeline, t) } : null;

  const time = (iso: string) => new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: replay?.tz }).format(new Date(iso));
  const marks = combine([
    ...(on.has("heat") && replay ? [heatMarks(replay, t)] : []),
    ...(on.has("pm") && tasks.data ? [pmMarks(tasks.data.rows, machineIds, tasks.data.at)] : []),
    ...(on.has("health") && signals.data ? [healthMarks(signals.data.rows, machineIds, time)] : []),
    ...(on.has("constraint") && replay ? [constraintMarks(timeline, machineIds, t)] : []),
  ]);

  return {
    on,
    toggle: (id: OverlayId) => setOn((s) => { const next = new Set(s); if (!next.delete(id)) next.add(id); return next; }),
    replaying,
    openReplay: () => setReplaying(true),
    closeReplay: () => { setReplaying(false); setPlaying(false); setAt(null); setStart(null); },
    shift: replay?.shift ?? null,
    replay,
    chooseShift: (iso: string) => { setStart(iso); setAt(null); setPlaying(false); },
    t, shiftStart, end,
    seek: (ms: number) => setAt(ms),
    playing: playing && t < end,
    togglePlay: () => {
      if (playing && t < end) return setPlaying(false);
      if (t >= end) setAt(shiftStart);
      setPlaying(true);
    },
    speed, setSpeed,
    frame, marks,
    error: (needHistory ? history.error : null) ?? (on.has("pm") ? tasks.error : null) ?? (on.has("health") ? signals.error : null),
  };
}

export type MapOverlays = ReturnType<typeof useMapOverlays>;
