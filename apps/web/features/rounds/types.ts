/** Operator rounds (brief 218): the shapes of services/api/src/api/routes/rounds.py, from the generated API types. */
import type { components } from "../../lib/api/schema";

type S = components["schemas"];
export type Rounds = S["RoundsOut"];
export type Round = S["RoundOut"];
export type Checkpoint = S["RoundCheckpoint"];
export type Period = S["RoundPeriod"];
export type Schedule = S["RoundSchedule"];
export type Team = S["RoundTeam"];
export type RunIn = S["RoundRunIn"];
export type Answer = S["AnswerIn"];
export type RunResult = S["RoundRunResult"];
export type Compliance = S["RoundComplianceOut"];
export type Trend = S["RoundTrend"];
export type Totals = S["RoundTotals"];
export type Frequency = Schedule["frequency"];
export type Status = S["RoundHistory"]["status"];

/** A finished round that has not reached the server yet (the rounds part of the floor outbox). */
export interface QueuedRun {
  run: RunIn;
  title: string;
  /** checkpoint id -> photo kept in the phone's IndexedDB until it is uploaded */
  photos: Record<string, string>;
  status: "waiting" | "rejected";
  error?: string;
}
