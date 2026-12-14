import type { Role } from "@/features/roles";
import type { TourStep } from "./machine";

export const TOUR_NAME = "Take the tour";

/**
 * The first-day tour (brief 176): at most six steps, so a new person sees the whole product in a minute. Home with the
 * setup checklist, where files go in, where a stop is worked, the spares that need attention, Results, and what waits
 * for a person. Skippable (Exit, Escape), never blocks a click, and reopened from the sidebar entry at any time.
 * Selectors only read the page; the tour fills in nothing and saves nothing.
 */
export const MAX_TOUR_STEPS = 6;

export const TOUR_STEPS: TourStep[] = [
  {
    id: "home",
    title: "Home: your first day",
    body: "A new line starts with a checklist of six files, in order, each with why it matters. Once they are in, Home shows the minutes lost this week and what to fix first.",
    path: "/",
    target: ['[data-testid="first-day"], main section[aria-label="Line cockpit"]', "main h1"],
  },
  {
    id: "add-data",
    title: "Add data: where files go in",
    body: "Start with the stop log, then work orders, the asset list, PLC exports, the storeroom list and manuals. Every import shows a preview first and lists any row it skips, with the reason.",
    path: "/add-data",
    target: ["main ul", "main h1"],
  },
  {
    id: "stops",
    title: "Stops: where a stop is worked",
    body: "A technician opens a stop and sees the fault, the manual page and what fixed it last time. Nothing is written to your plant systems.",
    path: "/incidents",
    target: ["main h1", "main"],
  },
  {
    id: "spares",
    title: "Spares: flagged before they fail",
    body: "Parts are ranked by lifecycle status, failures and criticality, so a discontinued part with none on the shelf shows early. A replacement is only a proposal until a person checks it.",
    path: "/spares",
    target: ['[aria-labelledby="spares-list-title"]', "main h1"],
  },
  {
    id: "results",
    title: "Results: minutes recovered",
    body: "Results compares the pilot with the days before it: downtime minutes, time to repair and repeat stops. Every number says how it was computed.",
    path: "/settings/plan",
    target: ["main h1", "main"],
  },
  {
    id: "review",
    title: "AI suggestions need a person",
    body: "AI reads manuals and vendor pages and proposes facts with a quote and a confidence. Nothing counts until a person confirms it here.",
    path: "/review",
    target: ['article[aria-label*=" proposal "]', 'ul[aria-label="Proposals waiting for review"]', "main h1"],
  },
];

/** The same six steps, in the order each role needs them (brief 173's roles). No role chosen: the default order. */
const ORDER: Record<Role, string[]> = {
  manager: ["home", "results", "add-data", "stops", "spares", "review"],
  maintenance: ["home", "stops", "spares", "add-data", "results", "review"],
  "line-owner": TOUR_STEPS.map((s) => s.id),
  quality: ["home", "stops", "results", "review", "add-data", "spares"],
  controls: ["home", "add-data", "review", "stops", "results", "spares"],
};

/** The tour for a role: never more than MAX_TOUR_STEPS, never a step the others lack. */
export function tourStepsFor(role?: Role | null): TourStep[] {
  if (!role) return TOUR_STEPS;
  return ORDER[role].flatMap((id) => TOUR_STEPS.filter((s) => s.id === id));
}
