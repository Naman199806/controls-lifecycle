/**
 * Onboarding wizard state, kept in sessionStorage so a refresh does not lose progress.
 * Pure: storage is passed in, and every access is wrapped so a blocked storage never throws.
 */

export type OnboardingStep = 1 | 2 | 3 | 4 | 5;

/** Which of the step-4 cards the first data came from (shown on the report step). */
export type DataSourceId = "assets" | "plc" | "manual";

export interface OnboardingState {
  step: OnboardingStep;
  companyName: string;
  tenantId: string | null;
  plantName: string;
  lineName: string;
  plantId: string | null;
  lineId: string | null;
  /** Machine created by the step-4 upload; Finish opens it. */
  machineId: string | null;
  /** Set when the user picks a data card in step 4; the report step reads it. */
  firstSource: DataSourceId | null;
}

export const ONBOARDING_KEY = "cl.onboarding.v2";

export const INITIAL_ONBOARDING: OnboardingState = {
  step: 1, companyName: "", tenantId: null, plantName: "", lineName: "", plantId: null, lineId: null, machineId: null, firstSource: null,
};

export const STEP_LABELS: Record<OnboardingStep, string> = {
  1: "Company",
  2: "AI: your choice",
  3: "Plant and line",
  4: "Add your first data",
  5: "Your first report",
};

type Store = Pick<Storage, "getItem" | "setItem" | "removeItem">;

function isStep(n: unknown): n is OnboardingStep {
  return n === 1 || n === 2 || n === 3 || n === 4 || n === 5;
}

const str = (v: unknown, fallback = ""): string => (typeof v === "string" ? v : fallback);
const idOrNull = (v: unknown): string | null => (typeof v === "string" && v ? v : null);

export function loadOnboarding(store: Store | null | undefined): OnboardingState {
  try {
    const raw = store?.getItem(ONBOARDING_KEY);
    if (!raw) return INITIAL_ONBOARDING;
    const o = JSON.parse(raw) as Record<string, unknown>;
    return {
      step: isStep(o.step) ? o.step : 1,
      companyName: str(o.companyName),
      tenantId: idOrNull(o.tenantId),
      plantName: str(o.plantName),
      lineName: str(o.lineName),
      plantId: idOrNull(o.plantId),
      lineId: idOrNull(o.lineId),
      machineId: idOrNull(o.machineId),
      firstSource: o.firstSource === "assets" || o.firstSource === "plc" || o.firstSource === "manual" ? o.firstSource : null,
    };
  } catch {
    return INITIAL_ONBOARDING;
  }
}

export function saveOnboarding(store: Store | null | undefined, s: OnboardingState): void {
  try { store?.setItem(ONBOARDING_KEY, JSON.stringify(s)); } catch { /* storage blocked: progress is lost on refresh only */ }
}

export function clearOnboarding(store: Store | null | undefined): void {
  try { store?.removeItem(ONBOARDING_KEY); } catch { /* ignore */ }
}

/** Where Finish goes: the imported machine, else the plants list. */
export function finishHref(s: Pick<OnboardingState, "machineId">): string {
  return s.machineId ? `/machines/${encodeURIComponent(s.machineId)}` : "/plants";
}
