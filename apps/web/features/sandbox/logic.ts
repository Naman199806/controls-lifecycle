import type { StepId } from "./types";

export const STEP_ORDER: StepId[] = ["fault", "fix", "no-spare", "cockpit"];
export const STEP_LABEL: Record<StepId, string> = {
  fault: "A fault happens", fix: "The fix, cited", "no-spare": "No spare", cockpit: "The cockpit",
};
export const TOKEN_KEY = "racklore-sandbox-token";

/** "23h 59m left", "4m left", "Expired". Counts down from the server's clock, not the browser's date. */
export function countdown(secondsLeft: number): string {
  if (secondsLeft <= 0) return "Expired";
  const h = Math.floor(secondsLeft / 3600);
  const m = Math.floor((secondsLeft % 3600) / 60);
  if (h > 0) return `${h}h ${m}m left`;
  return m > 0 ? `${m}m left` : "Under a minute left";
}

export function nextStep(step: StepId): StepId | null {
  const i = STEP_ORDER.indexOf(step);
  return i >= 0 && i < STEP_ORDER.length - 1 ? STEP_ORDER[i + 1] : null;
}

/** "rung 15" -> "FILLER2_MAIN_export.txt · rung 15" for a citation chip. */
export function citationLabel(c: { file: string; locator: string }): string {
  return `${c.file.split("/").pop()} · ${c.locator}`;
}

export function qtyLabel(qty: number | null): string {
  return qty === null ? "not filled in" : String(qty);
}
