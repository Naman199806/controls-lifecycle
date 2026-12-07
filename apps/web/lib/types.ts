import type { components } from "./api/schema";

type S = components["schemas"];

// Generated from contracts/openapi.json via lib/api/schema.d.ts. Do not hand-copy these.
export type Controller = S["ControllerOut"];
export type Device = S["DeviceOut"];
export type IngestResult = S["IngestResponse"];
export type StoreroomItem = S["StoreroomItemModel"];
export type Match = S["MatchOut"];
export type MatchType = Match["match_type"];
export type StoreroomImportResult = S["StoreroomImportResponse"];
export type NameplateProposal = S["NameplateOut"];
export type CopilotAnswer = S["CopilotResponse"];

// UI-only types.
export type SourceType = "l5x" | "aml" | "csv";
export type ChatTurn = { role: "user" | "assistant"; text: string };

// Jobs + verdict (wave 6)
export type JobStatus = S["JobStatus"];
export type JobAccepted = S["JobAccepted"];
export type JobState = "queued" | "running" | "succeeded" | "failed";
export type CandidateIn = S["CandidateIn"];
export type Citation = S["Citation"];
export type Verdict = S["Verdict"];
export type VerdictResult = Verdict["result"];
