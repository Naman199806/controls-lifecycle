import { DEMO_FAULT, DEMO_FIX_PART, DEMO_LINE, DEMO_MACHINES, DEMO_PLANT } from "../demo";
import type { TourStep } from "./machine";

const CAPPER = `/machines/${DEMO_MACHINES.capper.id}`;
const LINE = `/lines/${DEMO_LINE.id}`;
/** The five use cases page (brief 133). Its step joins the tour only when the page exists. */
export const USE_CASES_PATH = "/use-cases";
export const TOUR_NAME = "Show me Racklore";

/**
 * Tour v3, "Show me Racklore" (brief 137): for investors and buyers. It starts on Home, where the line owner's day
 * starts (the line cockpit), then follows the five demo use cases of brief 133 on the demo line (features/demo):
 * night-shift stop, discontinued part, unapproved PLC change, retrofit that proves itself, new tech answered from
 * line main. A use case whose page or demo data is missing is skipped (`skipUnless`), never shown broken.
 * Selectors only read the page. The one input is the Troubleshoot lookup (`fill`), which saves nothing.
 */
export const TOUR_STEPS: TourStep[] = [
  {
    id: "home",
    title: "Home: the line owner's day",
    body: `Home opens on ${DEMO_LINE.name}: how it is running, what it lost this week in minutes and dollars, and what to do first. Every item says why it is on the list.`,
    path: "/",
    target: ['main section[aria-label="Line cockpit"] section[aria-label="Do today"]', 'main section[aria-label="Line cockpit"]', "main h1"],
  },
  {
    id: "night-stop",
    title: "1 · Night-shift stop, owner away",
    body: `Fault ${DEMO_FAULT.code} at 2 a.m.: the tech looks it up from the floor and gets the fix with the manual page and the work order from last time. No call to the owner at home.`,
    path: `${CAPPER}/troubleshoot`,
    fill: { field: "main form input:not([type=file])", value: DEMO_FAULT.code },
    // The "Last time this happened" card (data-tour="last-time"); the old position is a fallback.
    target: ["main [data-tour=\"last-time\"]", "main .scroll-mt-4 > .space-y-4 > section:nth-last-child(2)", "main .scroll-mt-4 > .space-y-4", "main form"],
  },
  {
    id: "discontinued",
    title: "2 · A discontinued part, flagged early",
    body: `Spares to buy ranks parts by lifecycle status, failures and criticality, so ${DEMO_FIX_PART.catalogNumber} with none on the shelf is flagged before it is needed. A replacement is only a proposal until a person checks it.`,
    path: `/spares?plant=${DEMO_PLANT.id}`,
    target: ['[aria-labelledby="spares-list-title"]', "main h1"],
  },
  {
    id: "unapproved-change",
    title: "3 · The PLC change nobody approved",
    body: "A program change with no approved change request is flagged on the line. The request is filed after the fact, with the change attached as evidence.",
    path: `${LINE}/changes`,
    target: ['main section[aria-label="Unapproved PLC changes"]', 'main section[aria-label="Change requests"]'],
    skipUnless: ['main section[aria-label="Unapproved PLC changes"]', 'main section[aria-label="Change requests"]'],
  },
  {
    id: "retrofit",
    title: "4 · A retrofit that proves itself",
    body: "A project's result comes from the line's own data: OEE before and after over the same number of production days, and the payback from a fixed calculator.",
    path: `${LINE}/projects`,
    target: ['main table[aria-label="Projects"]', 'main ul[aria-label="Projects"]'],
    skipUnless: ['main table[aria-label="Projects"]', 'main ul[aria-label="Projects"]'],
  },
  {
    id: "line-main",
    title: "5 · New tech, senior expert retired",
    body: "What the line's experts know lives in line main, reviewed and versioned. A new tech gets the same answer, citing where it came from.",
    path: `${LINE}/hub`,
    target: ['main section[aria-label="Line main"]'],
    skipUnless: ['main section[aria-label="Line main"]'],
  },
  {
    id: "review",
    title: "AI suggestions need a person",
    body: "AI reads manuals and vendor pages and proposes facts with a quote and a confidence. Nothing counts until a person confirms it here.",
    path: "/review",
    target: ['article[aria-label*=" proposal "]', 'ul[aria-label="Proposals waiting for review"]', "main h1"],
  },
  {
    id: "use-cases",
    title: "The five stories, with sources",
    body: "Each story shows its numbers with their public source, and marks what is a demo scenario on sample data.",
    path: USE_CASES_PATH,
    requires: USE_CASES_PATH,
    target: ["main h1", "main"],
  },
];
