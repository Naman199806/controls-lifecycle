/**
 * Demo use cases (brief 133): five stories on the one demo story's line (brief 150: Lakeside Bottling, Line 2,
 * lib/mock/story), each a dated event in its 60-day history and a guided walkthrough through real demo screens.
 * Public figures cite benchmarks.ts; every Racklore number comes from the story's stops by a fixed formula
 * (lib/mock/story storyNumbers, the same as scripts/seed_demo.py use_case_results) and is labelled DEMO_LABEL.
 */
import { DEMO_LINE, DEMO_MACHINES, DEMO_PLANT } from "../demo";
import { COST_PER_HOUR, PLANT, event, fmtDay, storyNumbers } from "../../lib/mock/story";
import { benchmark, type Industry } from "./benchmarks";

export const DEMO_LABEL = "demo scenario on sample data";
export const DEMO_INDUSTRY: Industry = "fmcg"; // a bottling line

/** The plant's own cost of downtime in the story (data/rehearsal/stops.json). */
export const STORY_COST_PER_HOUR = COST_PER_HOUR;

export type SourceRef = { kind: "benchmark"; id: string } | { kind: "demo" };
export interface UseCaseNumber { key: string; label: string; value: string; source: SourceRef }
export interface WalkStep { title: string; body: string; href: string; screen: string }
export interface UseCase {
  id: string;
  title: string;
  summary: string;
  situation: string;
  industry: Industry;
  sources: string[];
  steps: WalkStep[];
}

const LINE = `/lines/${DEMO_LINE.id}`;
const FILLER = `/machines/${DEMO_MACHINES.filler.id}`;
const CAPPER = `/machines/${DEMO_MACHINES.capper.id}`;
const ON = (id: string) => `${fmtDay(event(id).date)}, ${PLANT.label}`;
const situation = (id: string) => `${ON(id)}. ${event(id).event}`;

export const USE_CASES: readonly UseCase[] = [
  {
    id: "night-shift-filler-stop",
    title: "Night-shift filler stop, owner away",
    summary: "Filler fault F201 at the end of the night shift. The tech fixes it from the floor app with line main's saved fix.",
    situation: situation("night-shift-filler-stop"),
    industry: DEMO_INDUSTRY,
    sources: ["siemens-tcod-2024-fmcg", "abb-value-of-reliability"],
    steps: [
      { screen: "Line cockpit", href: LINE, title: "The stop tops the cockpit", body: "Filler stopped on F201 is the first item for the line." },
      { screen: "Floor app", href: "/floor", title: "The tech scans the filler", body: "The floor app opens the machine and line main's approved F201 guide first." },
      { screen: "Troubleshoot", href: `${FILLER}/troubleshoot`, title: "Fault, manual page, last time", body: "Look up F201: the answer cites the filler manual's fault table and the January 5 fix." },
      { screen: "Line main", href: `${LINE}/hub`, title: "The saved fix", body: "The guide the line owner saved on January 5, with its approver and revision." },
    ],
  },
  {
    id: "discontinued-ethernet-bridge",
    title: "Discontinued Ethernet bridge",
    summary: "The filler's 1756-ENBT, with none on the shelf, is flagged on day 1 with 1756-EN2T as the replacement to check.",
    situation: situation("discontinued-ethernet-bridge"),
    industry: DEMO_INDUSTRY,
    sources: ["rockwell-1756-enbt", "abb-value-of-reliability"],
    steps: [
      { screen: "Line cockpit", href: LINE, title: "Obsolete, no spare", body: "The cockpit flags the bridge before it fails." },
      { screen: "Parts", href: `${FILLER}/parts`, title: "Lifecycle status with its source", body: "Rockwell Automation lists 1756-EN2T as the functional replacement: a part to check, not a verdict." },
      { screen: "Spares", href: `/spares?plant=${DEMO_PLANT.id}`, title: "What to buy", body: "Spares to buy ranks the bridge from lifecycle status, failures and criticality." },
      { screen: "Projects", href: `${LINE}/projects`, title: "Open a project", body: "Plan the swap as a project with an owner and milestones." },
    ],
  },
  {
    id: "unapproved-plc-change",
    title: "The PLC change nobody approved",
    summary: "A rung change in the filler PLC with no approved change request is flagged, and the request is filed after the fact.",
    situation: situation("unapproved-plc-change"),
    industry: DEMO_INDUSTRY,
    sources: ["copia-code-downtime", "servicemax-user-error"],
    steps: [
      { screen: "PLC changes", href: `${FILLER}/changes`, title: "The rung that changed", body: "The version diff and the fault rate before and after. Racklore only reads the program." },
      { screen: "Line cockpit", href: LINE, title: "Flagged on the cockpit", body: "A change without an approved request shows up for the line owner." },
      { screen: "Change requests", href: `${LINE}/changes/new`, title: "File it after the fact", body: "The change request is filed so the record is complete." },
    ],
  },
  {
    id: "retrofit-proves-itself",
    title: "Retrofit that proves itself",
    summary: "Capper head 4 gets a new clutch instead of another adjustment. The stops before and after show whether it worked.",
    situation: situation("retrofit-proves-itself"),
    industry: DEMO_INDUSTRY,
    sources: ["siemens-tcod-2024"],
    steps: [
      { screen: "Troubleshoot", href: `${CAPPER}/troubleshoot`, title: "What the manual says", body: "C22: replace the chuck clutch assembly; adjusting only lasts days." },
      { screen: "Retrofit", href: `${CAPPER}/retrofit`, title: "The change", body: "The head 4 clutch replaced, with the part from the shelf." },
      { screen: "Projects", href: `${LINE}/projects`, title: "Before and after", body: "Head 4 torque faults in the 30 days before against the pilot after the swap, from the work orders." },
    ],
  },
  {
    id: "new-tech-expert-retired",
    title: "New tech, senior expert retired",
    summary: "The same F201 fault, answered from line main with cited sources for a new tech.",
    situation: situation("new-tech-expert-retired"),
    industry: DEMO_INDUSTRY,
    sources: ["deloitte-mi-workforce-2024", "servicemax-user-error"],
    steps: [
      { screen: "Ask the line", href: `${LINE}/ask`, title: "Ask in plain words", body: "The answer comes from line main and cites its sources. A person confirms before acting." },
      { screen: "Line main", href: `${LINE}/hub`, title: "Where the answer comes from", body: "The approved guide the answer cites." },
      { screen: "Troubleshoot", href: `${FILLER}/troubleshoot`, title: "The manual page", body: "The second cited source: the filler manual's fault table." },
    ],
  },
];

/** The story's numbers for one use case, from its stops and the plant's cost of downtime. Fixed formulas, no AI. */
export function numbersFor(id: string, costPerHour: number = STORY_COST_PER_HOUR): UseCaseNumber[] {
  return storyNumbers(id, costPerHour).map((n) => ({
    key: n.key, label: n.label, value: n.value,
    source: n.source === "demo" ? { kind: "demo" as const } : { kind: "benchmark" as const, id: n.source.benchmark },
  }));
}

export function findUseCase(id: string): UseCase | undefined {
  return USE_CASES.find((u) => u.id === id);
}

/** A story may quote an industry figure only for its own industry. Throws on a mismatch. */
export function checkCitations(u: UseCase): void {
  for (const id of u.sources) {
    const b = benchmark(id);
    if (b.industry !== "all" && b.industry !== u.industry) {
      throw new Error(`${u.id}: ${id} is a ${b.industry} figure (industry mismatch)`);
    }
  }
}
