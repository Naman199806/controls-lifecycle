/** Go-live doctor (brief 138): pure helpers for the checklist page. */
import type { DoctorCheck, DoctorReport } from "./types";

export type DoctorGroup = "env" | "services";

/** Env checks first (set / missing), then the live services, in the API's order. */
export function groupChecks(checks: DoctorCheck[]): Record<DoctorGroup, DoctorCheck[]> {
  return {
    env: checks.filter((c) => c.key.startsWith("env:")),
    services: checks.filter((c) => !c.key.startsWith("env:")),
  };
}

/** The first failing check: the one to fix next (the doctor's order is the order to fix in). */
export function nextFix(r: DoctorReport): DoctorCheck | null {
  return r.checks.find((c) => !c.ok) ?? null;
}

export function headline(r: DoctorReport): string {
  if (r.checks.length === 0) return "No checks ran";
  if (r.ok) return `All ${r.checks.length} checks pass. Ready to go live.`;
  return `${r.failed} of ${r.checks.length} checks fail`;
}

/** What "Copy diagnosis" puts on the clipboard: check names and results only. Never a fix text, never a value (the
 *  API never sends one). Safe to paste in a chat or an issue. */
export function diagnosisText(r: DoctorReport, when: Date): string {
  const lines = r.checks.map((c) => `${c.ok ? "PASS" : "FAIL"}  ${c.name}: ${c.detail}`);
  return [`Racklore go-live doctor, ${when.toISOString().slice(0, 16).replace("T", " ")} UTC`, headline(r), "", ...lines].join("\n");
}
