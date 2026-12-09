/** Shapes of the public sandbox API (brief 127). Mirrors services/api routes/sandbox.py. */
export type StepId = "fault" | "fix" | "no-spare" | "cockpit";

export interface Citation { label: string; file: string; locator: string; quote: string | null }
export interface SpareRow { row: number; raw_catalog: string; catalog: string; qty: number | null; bin: string; description: string; area: string; needs_cleanup: boolean }
export interface SpareView { catalog: string; on_hand: number; lifecycle: string; summary: string; rows: SpareRow[] }
export interface Step { step: StepId; title: string; headline: string; body: string; citations: Citation[]; spare: SpareView | null; next: StepId | null }
export interface SandboxSession {
  plant: string; line: string; synthetic: boolean; expires_at: string; seconds_left: number;
  steps: StepId[]; visited: StepId[]; asks_left: number; token?: string | null;
}
export interface Cockpit {
  plant: string; line: string;
  machines: { name: string; status: string; open_issue: string | null }[];
  counts: Record<string, number>; cleanup_notes: string[]; open_questions: string[];
}
export interface AskResult { answer: string; canned: boolean; asks_left: number; note: string }
