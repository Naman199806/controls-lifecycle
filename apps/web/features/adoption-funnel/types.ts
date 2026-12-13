/** Adoption funnel (brief 192). Product events only: a step, a role, a line and a time, keyed by an opaque account id.
 *  No names, no emails, no screen recording. */
export const STEPS = [
  { key: "invited", label: "Invited" },
  { key: "first_login", label: "First login" },
  { key: "first_upload", label: "First upload" },
  { key: "first_stop_viewed", label: "First stop viewed" },
  { key: "first_fix_logged", label: "First fix logged" },
  { key: "first_result_viewed", label: "First result viewed" },
] as const;

export type StepKey = (typeof STEPS)[number]["key"];

export interface FunnelEvent {
  step: StepKey;
  tenant: string;
  /** Opaque id, not a name. The admin sees the person's name only on the Team page. */
  account: string;
  role: string;
  plant: string;
  line: string;
  at: string;
}

export type EaseTrigger = "first_upload" | "first_fix_logged";

export interface EaseAnswer { trigger: EaseTrigger; tenant: string; score: number; comment: string; at: string }

export interface FunnelFilter { now: Date; days?: number; plant?: string; role?: string }

export interface StepCount { key: StepKey; label: string; count: number; kept: number | null; dropped: number }
export interface StuckAccount { account: string; role: string; plant: string; line: string; lastAt: string }
