import {
  DEMO_DRIFT, DEMO_FAULT, DEMO_FIX_PART, DEMO_LINE, DEMO_MACHINES, DEMO_PLANT, DEMO_PROPOSALS_PATH, DEMO_TOP_LOSS,
} from "../demo";
import type { TourStep } from "./machine";

const CAPPER = `/machines/${DEMO_MACHINES.capper.id}`;
const capper = DEMO_MACHINES.capper.name;

/**
 * Tour v2: one story on the demo line (features/demo), from a downtime loss to the fix and its payback.
 * Selectors only read the page. The one input is the Troubleshoot lookup (`fill`), which saves nothing.
 */
export const TOUR_STEPS: TourStep[] = [
  {
    id: "kpis",
    title: "Line KPIs and the top loss",
    body: `OEE for ${DEMO_LINE.name} comes from MES exports with the ISO 22400 formulas. The biggest unplanned loss this week is ${DEMO_TOP_LOSS.reasonText.toLowerCase()} on the ${capper}.`,
    path: `/lines/${DEMO_LINE.id}/kpis`,
    target: ['main section:has(> ol > li a[href$="#risk"])', "main h1"],
  },
  {
    id: "machine",
    title: "The machine behind the loss",
    body: `The ${capper} is the capper on this line. Its risk score weighs criticality, downtime cost, lifecycle and spares.`,
    path: CAPPER,
    target: ["#risk", "main h1"],
  },
  {
    id: "troubleshoot",
    title: "Fault code, manual page, last time",
    body: `We look up fault ${DEMO_FAULT.code} from the screen. The answer cites the manual page and the work order from the last time this happened.`,
    path: `${CAPPER}/troubleshoot`,
    fill: { field: "main form input:not([type=file])", value: DEMO_FAULT.code },
    // The "Last time this happened" card (data-tour="last-time"); the old position is a fallback.
    target: ["main [data-tour=\"last-time\"]", "main .scroll-mt-4 > .space-y-4 > section:nth-last-child(2)", "main .scroll-mt-4 > .space-y-4", "main form"],
  },
  {
    id: "process",
    title: "Cap torque drifting",
    body: `${DEMO_DRIFT.name} crept up hours before the jams. Each flag names the Nelson rule that fired, so anyone can check it.`,
    path: `${CAPPER}/process`,
    target: ['main section[aria-labelledby^="flags-"]', "main h1"],
  },
  {
    id: "spares",
    title: "The part the fix needs",
    body: `The fix needs drive ${DEMO_FIX_PART.catalogNumber}, and none is on the shelf. Spares to buy ranks it from lifecycle status, failures and criticality.`,
    path: `/spares?plant=${DEMO_PLANT.id}`,
    target: ['[aria-labelledby="spares-list-title"]', "main h1"],
  },
  {
    id: "review",
    title: "AI suggestions need a person",
    body: "AI reads manuals and vendor pages and proposes facts with a quote and a confidence. Nothing counts until a person confirms it here.",
    path: "/review",
    target: ['article[aria-label*=" proposal "]', 'ul[aria-label="Proposals waiting for review"]', "main h1"],
  },
  {
    id: "report",
    title: "Share a report",
    body: "One page per plant or machine, highest risk first, with every source listed. Print it or save it as PDF for the budget meeting.",
    path: `/reports/plant/${DEMO_PLANT.id}`,
    target: ["[data-print-hide]", "main"],
  },
  {
    id: "proposal",
    title: "The fix, with payback",
    body: "AI drafts the improvement and a fixed calculator works out the payback from the line's own numbers. A person accepts or rejects it.",
    path: DEMO_PROPOSALS_PATH,
    requires: DEMO_PROPOSALS_PATH,
    target: ["main h1", "main"],
  },
];
