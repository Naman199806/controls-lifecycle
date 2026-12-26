/** Shapes of the map overlays and shift replay (brief 313). Shared by the 2D line map and the 3D view (brief 312). */
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type Replay = S["ReplayOut"];
export type ReplayShift = S["ReplayShift"];
export type ReplayMachine = S["ReplayMachine"];
export type ReplayStop = S["ReplayStop"];

export type OverlayId = "heat" | "pm" | "health" | "constraint";
/** 0 is nothing to act on; 3 is the worst. The words carry the meaning, the level only the emphasis. */
export type Level = 0 | 1 | 2 | 3;
export interface Mark { overlay: OverlayId | "onit"; level: Level; text: string }
/** Marks by machine id. */
export type Marks = ReadonlyMap<string, ReadonlyArray<Mark>>;

export interface PmTaskLike { machine_id: string; title: string; status: string; interval_days: number | null; last_done_at: string | null }
export interface SignalLike { machine_id: string; findings: ReadonlyArray<{ code: string; ongoing: boolean; since: string }> }
