/** Our live number beside the plant's (brief 369): the API's shapes, from the generated contract. */
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type LiveCheck = S["LiveCheckOut"];
export type LiveShift = S["LiveCheckShift"];
export type LiveMetric = S["MetricRow"];
export type LiveStopPair = S["StopPair"];
export type AddsUp = S["AddsUpOut"];
export type AddsUpReason = S["AddsUpReason"];
export type TypedBody = S["LiveCheckTypedIn"];
export type LimitsBody = S["LiveCheckLimitsIn"];
export type MethodBody = S["LiveCheckMethodIn"];
export type NoteBody = S["LiveCheckNoteIn"];
export type MetricName = NoteBody["metric"];
