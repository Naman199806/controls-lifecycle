/** Stop reasons (brief 211): the shapes of services/api/src/api/routes/stop_reasons.py, from the generated API types. */
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type StopReasonChoice = S["StopReasonChoice"];
export type StopSuggestion = S["StopSuggestionOut"];
export type StopQueueItem = S["StopQueueItem"];
export type StopQueue = S["StopQueueOut"];
export type StopReasonIn = S["StopReasonIn"];
export type StopReasonItemResult = S["StopReasonItemResult"];
export type StopMergeOut = S["StopMergeOut"];
export type StopSplitOut = S["StopSplitOut"];
export type StopHistory = S["StopHistory"];
export type StopReasonRow = S["StopReasonRow"];
export type StopCoverage = S["StopCoverageOut"];
export type StopCoverageShift = S["StopCoverageShift"];

/** A reason given on the phone that has not reached the server yet (the stop-reasons part of the floor outbox). */
export interface QueuedReason {
  client_id: string;
  stop_id: string;
  segment: 0 | 1;
  reason_id: string;
  reason_label: string;
  note: string | null;
  /** A photo waiting on the phone; uploaded first, then `photo_ref` is set. */
  photo_id: string | null;
  photo_ref: string | null;
  confirmed_suggestion: boolean;
  at: string;
  status: "waiting" | "rejected";
  error?: string;
}
