import { DEFAULT_DEVICE_PATH, type TourContext, type TourStep } from "./machine";

/** Mock-mode demo IDs (features/plants/mock-db.ts). */
const DEMO_PLANT = "plant-akron";
const DEMO_MACHINE = "mach-filler";

const device = (tab: string) => (ctx: TourContext) => `${ctx.devicePath ?? DEFAULT_DEVICE_PATH}?tab=${tab}`;

/** The 2-minute investor walk-through. Selectors only read the page; nothing is clicked or saved. */
export const TOUR_STEPS: TourStep[] = [
  {
    id: "tiles",
    title: "Risk at a glance",
    body: "These tiles count the parts that are End of Life, Discontinued or have no spare on the shelf. Plant managers start here.",
    path: "/",
    target: ['[data-tour="risk-tiles"]', "main h1"],
  },
  {
    id: "top-risk",
    title: "The riskiest part first",
    body: "Every device gets a rule-based risk score from lifecycle, spares, criticality and downtime cost. Next we open the top one.",
    path: "/",
    target: ['[data-tour="top-risk"]', '[data-tour="risk-tiles"]', "main h1"],
    capturesDevice: true,
  },
  {
    id: "lifecycle",
    title: "Lifecycle with its source",
    body: "Each lifecycle status links to the vendor page it came from. Only confirmed facts set the status shown at the top.",
    path: device("lifecycle"),
    target: ["#dev-panel-lifecycle", "main h1"],
  },
  {
    id: "verdict",
    title: "Rule verdict, cited",
    body: "Whether a replacement fits is decided by deterministic rules, each with a cited source. AI can explain a verdict but never sets one.",
    path: device("replacement"),
    target: ["#dev-panel-replacement", "main h1"],
  },
  {
    id: "migration",
    title: "Migration plan",
    body: "Rank successor parts with the rule engine, then read a draft plan for the upgrade.",
    path: device("migration"),
    target: ["#dev-panel-migration", "main h1"],
  },
  {
    id: "review",
    title: "AI suggestions need a person",
    body: "AI reads vendor pages and proposes lifecycle facts with a quote and a confidence. Nothing counts until a person confirms it here.",
    path: "/review",
    target: ['article[aria-label*=" proposal "]', 'ul[aria-label="Proposals waiting for review"]', "main h1"],
  },
  {
    id: "report",
    title: "Share a risk report",
    body: "One page per plant or machine, highest risk first, with every source listed. Print it or save it as PDF for the budget meeting.",
    path: `/reports/plant/${DEMO_PLANT}`,
    target: ["[data-print-hide]", "main"],
  },
  {
    id: "walkdown",
    title: "Walkdown on a phone",
    body: "On the floor, a technician checks each cabinet against the PLC file and notes what differs. It works offline and syncs later.",
    path: `/walkdown?machine=${DEMO_MACHINE}`,
    target: ["main h1", "main"],
  },
];
