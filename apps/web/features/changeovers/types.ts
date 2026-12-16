/** Shapes of routes/changeovers.py, from the generated contract. Only types. */
import type { components } from "../../lib/api/schema";

type S = components["schemas"];
export type Overview = S["ChangeoverOverview"];
export type Entry = S["ChangeoverEntry"];
export type Pair = S["ChangeoverPair"];
export type Template = S["ChangeoverTemplate"];
export type Step = S["ChangeoverStepIn"];
export type Setting = S["ChangeoverSetting"];
export type Floor = S["ChangeoverFloor"];
export type Run = S["ChangeoverRun"];
export type Op = S["ChangeoverOp"];
export type OpResult = S["ChangeoverOpResult"];
export interface StepStat { id: string; name: string; kind: string; target: number | null; samples: number; median: number | null; best: number | null; spread: number | null }
export interface Week { week: string; count: number; total_minutes: number; average_minutes: number }
