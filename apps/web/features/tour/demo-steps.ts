import type { TourStep } from "./machine";

export const DEMO_TOUR_NAME = "Sales demo";

/**
 * The ten-minute sales demo (brief 286): eight stops on the sample plant, in the order that sells. Each stop has
 * presenter notes (what to say, the question to ask the manager), shown only behind the Presenter notes toggle.
 * Selectors only read the page; the demo fills in nothing and saves nothing.
 */
export const DEMO_STEPS: TourStep[] = [
  {
    id: "live-floor",
    title: "The live floor",
    body: "Filler line 1 right now: what is running, what is stopped, and for how long. Sample plant data.",
    path: "/lines/line-a1/live",
    target: ["main h1", "main"],
    notes: {
      say: "This is the floor as your shift lead sees it: every machine, running or stopped, with the minutes it has been stopped. Nothing here is typed in by hand.",
      ask: "Where do you find this out today when the line stops at 2am?",
    },
  },
  {
    id: "act-now",
    title: "An act-now card",
    body: "The biggest loss this week, with one button: Act on this. The cap press jam tops the line's downtime.",
    path: "/lines/line-a1",
    target: ['[aria-label*="Biggest loss"]', 'main section[aria-label="Line cockpit"]', "main h1"],
    notes: {
      say: "We rank the week's losses by minutes and put the top one in front of whoever owns the line. The cap press jams are the top loss: cap torque drifted past its limit and it stopped twice in one night.",
      ask: "Who owns this loss at your plant, and how soon do they hear about it?",
    },
  },
  {
    id: "last-fix",
    title: "The fix found from last time",
    body: "The same fault code happened before. What fixed it then is one click away: spindle drive replaced, work order WO-1142.",
    path: "/machines/mach-press/history",
    target: ["main h1", "main"],
    notes: {
      say: "The fix from last time was captured by voice at the machine by the technician who did it. Racklore found it again because the fault code matches. It is a record, not a guess.",
      ask: "When your most experienced technician retires, where does what they know go?",
    },
  },
  {
    id: "work-order",
    title: "The work order",
    body: "Acting on the loss makes a work order with the likely cause, an owner and a due date. Racklore counts this fault before and after.",
    path: "/tickets/seed-3",
    target: ["main h1", "main"],
    notes: {
      say: "One click made this. It names the fault, the owner and the due date. Racklore counts the same fault for 14 days before and after, in counts only. Nothing is written to your maintenance system.",
      ask: "How many of your work orders say why the machine stopped?",
    },
  },
  {
    id: "weekly-review",
    title: "The weekly review",
    body: "Monday's meeting, prepared: what changed, what came back, what is still open. A person closes each item.",
    path: "/lines/line-a1/review",
    target: ["main h1", "main"],
    notes: {
      say: "Over three weeks the minutes come back. The review lists what was fixed, what recovered and what is still open, so the meeting takes ten minutes, not an hour of finding numbers.",
      ask: "Who prepares your weekly production review, and how long does it take them?",
    },
  },
  {
    id: "explained-number",
    title: "Every number explained",
    body: "Click any number to see its formula, its inputs and where each came from. Try OEE on the line card.",
    path: "/my-lines",
    target: ['[data-testid="line-card"] [data-metric="oee"]', '[data-testid="line-card"]', "main h1"],
    notes: {
      say: "Click OEE: the formula, the definition it comes from, the inputs and whether the data is live. If someone doubts a number, they can see exactly how it was made.",
      ask: "Which number in your last review did someone not believe?",
    },
  },
  {
    id: "pilot-scorecard",
    title: "The pilot scorecard",
    body: "Minutes recovered against a baseline locked before go-live, with the things that could distort it flagged.",
    path: "/go-live/pilot-proof",
    target: ["main h1", "main"],
    notes: {
      say: "The baseline is locked before go-live, so we cannot move the goalposts afterwards. Confounders like volume changes are flagged and the confidence is stated in plain words.",
      ask: "What result after 30 days would make this pilot a yes for you?",
    },
  },
  {
    id: "trust",
    title: "The trust page",
    body: "Read-only toward your plant systems, your data kept apart from everyone else's, and no AI deciding what is safe to install.",
    path: "/trust",
    target: ["main h1", "main"],
    notes: {
      say: "Racklore only reads. It never writes to a PLC, MES or CMMS. Compatibility verdicts come from fixed rules with a cited source, never from AI.",
      ask: "Who at your site would need to approve this, and what would they want to see first?",
    },
  },
];

export const DEMO_TOUR_STEP_COUNT = 8;

/** The demo is one story told in one order, whatever the viewer's role. */
export function demoStepsFor(): TourStep[] {
  return DEMO_STEPS;
}
