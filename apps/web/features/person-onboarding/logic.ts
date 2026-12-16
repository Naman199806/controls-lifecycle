/**
 * Onboard every person in 15 minutes (brief 228): pure rules. The server decides in production
 * (packages/store person_onboarding.py); the offline sample runs the same order here. No AI.
 */
import type { Step, StepKey } from "./types";

export const STEP_LABEL: Record<StepKey, string> = {
  sign_in: "Sign in", patch: "Confirm your patch", action: "One real action", numbers: "Your numbers", goals: "Agree goals",
};

/** At most five. No department: no action. No proposed goals: no goals step, and nothing shown. */
export function stepsFor(department: string | null, goalsWaiting = 0, goalsAnswered = false): StepKey[] {
  return ["sign_in", "patch", ...(department ? ["action" as const] : []), "numbers",
    ...(goalsWaiting > 0 || goalsAnswered ? ["goals" as const] : [])];
}

/** Each step is done, skipped, current or todo. Current is the first one neither done nor skipped: resume there. */
export function flow(steps: StepKey[], done: Iterable<string>, skipped: Iterable<string>): Step[] {
  const d = new Set(done), s = new Set(skipped);
  let current = false;
  return steps.map((key) => {
    let status: Step["status"];
    if (d.has(key)) status = "done";
    else if (s.has(key)) status = "skipped";
    else if (!current) { status = "current"; current = true; }
    else status = "todo";
    return { key, label: STEP_LABEL[key], status };
  });
}

export const currentStep = (steps: Step[]) => (steps.find((s) => s.status === "current")?.key ?? null) as StepKey | null;

export const fullLink = (origin: string, path: string) => `${origin.replace(/\/$/, "")}${path}`;

const inviteText = (reason: string, link: string) => `${reason}. Open this link to join: ${link}`;

export const mailtoHref = (email: string, reason: string, link: string) =>
  `mailto:${encodeURIComponent(email)}?subject=${encodeURIComponent("Your Racklore invite")}&body=${encodeURIComponent(inviteText(reason, link))}`;

/** A text message with the link: the sender picks the number in their own phone. */
export const smsHref = (reason: string, link: string) => `sms:?&body=${encodeURIComponent(inviteText(reason, link))}`;

export interface SetupRow { invited: boolean; signed_in: boolean; step3: boolean }

export const setupCounts = (rows: SetupRow[]) => ({
  total: rows.length, invited: rows.filter((r) => r.invited).length,
  signedIn: rows.filter((r) => r.signed_in).length, step3: rows.filter((r) => r.step3).length,
});

/** One item per line; blank lines dropped. */
export const itemsFromText = (text: string) => text.split("\n").map((s) => s.trim()).filter(Boolean);
