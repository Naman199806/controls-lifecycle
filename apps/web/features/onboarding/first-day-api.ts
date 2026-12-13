/**
 * What is imported so far, for the first-day checklist (brief 176). Read-only. With an API: the line's onboarding card
 * counts and its stop counts (the same numbers the pilot checklist and Home show). Offline (sample mode) the demo
 * company already has everything, and `?empty=1` makes it an empty tenant for the browser spec: the flag sticks for the
 * tab (sessionStorage) until `?empty=0`, and `rl.demo.imported` can add counts to stand in for imports (files are not
 * read in sample mode).
 */
import { API_CONFIGURED } from "@/lib/api";
import { getFocusHome } from "@/features/focus/api";
import { windowLabel } from "@/features/focus/logic";
import { listLines, listPlants } from "@/features/plants/api";
import { getOnboarding } from "./pilot-api";
import { NO_COUNTS, type FirstDayCounts } from "./first-day-logic";

export const EMPTY_FLAG_KEY = "rl.demo.empty";
export const IMPORTED_KEY = "rl.demo.imported";
const FULL: FirstDayCounts = { stops: 86, work_orders: 214, assets: 41, plc: 6, storeroom: 530, manuals: 12 };

const session = () => { try { return window.sessionStorage; } catch { return undefined; } };

/** Sample mode only: is this tab an empty tenant? Reads `?empty=1` once and remembers it. */
export function emptyDemo(): boolean {
  if (API_CONFIGURED || typeof window === "undefined") return false;
  const st = session();
  try {
    const q = new URLSearchParams(window.location.search).get("empty");
    if (q === "1") st?.setItem(EMPTY_FLAG_KEY, "1");
    else if (q === "0") st?.removeItem(EMPTY_FLAG_KEY);
    return st?.getItem(EMPTY_FLAG_KEY) === "1";
  } catch { return false; }
}

function demoCounts(): FirstDayCounts {
  if (!emptyDemo()) return { ...FULL };
  let extra: Partial<FirstDayCounts> = {};
  try { extra = JSON.parse(session()?.getItem(IMPORTED_KEY) ?? "{}") as Partial<FirstDayCounts>; } catch { /* ignore */ }
  const out = { ...NO_COUNTS };
  for (const k of Object.keys(out) as (keyof FirstDayCounts)[]) { const v = Number(extra[k]); if (Number.isFinite(v) && v > 0) out[k] = v; }
  return out;
}

/** The line the guide is about: the person's own, else the first line of the first plant. */
export async function firstLineId(preferred: string | null): Promise<string | null> {
  if (preferred) return preferred;
  if (!API_CONFIGURED) return "line-a1";
  for (const plant of await listPlants()) {
    const line = (await listLines(plant.id))[0];
    if (line) return line.id;
  }
  return null;
}

export async function getFirstDayCounts(lineId: string | null): Promise<FirstDayCounts> {
  if (!API_CONFIGURED) return demoCounts();
  if (!lineId) return { ...NO_COUNTS };
  const [ob, home] = await Promise.all([getOnboarding(lineId), getFocusHome(lineId).catch(() => null)]);
  const card = (k: string) => ob.cards.find((c) => c.key === k)?.count ?? 0;
  return {
    stops: home ? home.week.stops + home.baseline.stops : 0,
    work_orders: card("work_orders"), assets: ob.machines, plc: card("plc"), storeroom: card("spares"), manuals: card("manuals"),
  };
}

const DISMISS_KEY = "rl.firstday.dismissed";
export function isDismissed(): boolean { try { return window.localStorage.getItem(DISMISS_KEY) === "1"; } catch { return false; } }
export function dismiss(): void { try { window.localStorage.setItem(DISMISS_KEY, "1"); } catch { /* storage blocked: it comes back next visit */ } }

/** The baseline window the "found" panel names, from Home's own numbers: "Mar 3 – Apr 2", or null when unknown. */
export async function baselineWindow(lineId: string | null): Promise<string | null> {
  if (!lineId) return null;
  try {
    const home = await getFocusHome(lineId);
    return windowLabel(home.baseline);
  } catch { return null; }
}
