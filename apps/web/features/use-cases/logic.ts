/**
 * Demo use cases (brief 133): five stories on the demo line (features/demo), each a guided walkthrough
 * through real demo screens. Public figures cite benchmarks.ts; every Racklore number is computed here
 * by a fixed formula (same as scripts/seed_demo.py use_case_results) and labelled DEMO_LABEL.
 */
import { DEMO_LINE, DEMO_MACHINES, DEMO_PLANT } from "../demo";
import { benchmark, type Industry } from "./benchmarks";

export const DEMO_LABEL = "demo scenario on sample data";
export const DEMO_INDUSTRY: Industry = "fmcg"; // a bottling line

/** The Filler PLC cell's downtime cost setting in the plant mock (features/plants/mock-db.ts). */
export const FILLER_COST_PER_HOUR = 4800;

// Scenario inputs (demo scenario on sample data). Same values as scripts/seed_demo.py.
export const FIX_MINUTES_WITH_SAVED_FIX = 18;
export const FIX_MINUTES_WAITING_FOR_OWNER = 135;
export const NO_SPARE_EXPOSURE_HOURS = 8;
export const RETROFIT_COST = 18_000;
export const PLANNED_HOURS_PER_DAY = 20;
export const OEE_BEFORE = [69.4, 70.8, 69.9, 70.3, 70.6, 69.7, 70.1, 70.4, 69.8, 70.0] as const;
export const OEE_AFTER = [73.0, 73.6, 72.9, 73.5, 73.2, 73.1, 73.4, 72.8, 73.3, 73.2] as const;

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

export const USE_CASES: readonly UseCase[] = [
  {
    id: "night-shift-filler-stop",
    title: "Night-shift filler stop, owner away",
    summary: "Fault E-101 at 2 a.m. The tech fixes it from the floor app with line main's saved fix.",
    situation: "2 a.m. The filler stops on fault E-101. The line owner is asleep, but last month they saved the fix to line main.",
    industry: DEMO_INDUSTRY,
    sources: ["siemens-tcod-2024-fmcg", "abb-value-of-reliability"],
    steps: [
      { screen: "Line cockpit", href: LINE, title: "The stop tops the cockpit", body: "Filler stopped on E-101 is the first item for the line." },
      { screen: "Floor app", href: "/floor", title: "The tech scans the filler", body: "The floor app opens the machine and line main's approved E-101 guide first." },
      { screen: "Troubleshoot", href: `${FILLER}/troubleshoot`, title: "Fault, manual page, last time", body: "Look up E-101: the answer cites the manual page and last month's fix." },
      { screen: "Line main", href: `${LINE}/hub`, title: "The saved fix", body: "The guide the owner saved, with its approver and revision." },
    ],
  },
  {
    id: "discontinued-ethernet-bridge",
    title: "Discontinued Ethernet bridge",
    summary: "A 1756-ENBT with no spare is flagged ahead, with 1756-EN2T as the replacement to check.",
    situation: "A 1756-ENBT bridge is installed in the filler rack. It is discontinued and no spare is on the shelf.",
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
    summary: "A rung change with no approved change request is flagged, and the request is filed after the fact.",
    situation: "A rung change shows up in the filler program. Nobody approved a change request for it.",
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
    summary: "Filler fixture retrofit: OEE before and after from data, and the payback.",
    situation: "The team retrofitted the filler fixture. The manager asks whether it worked.",
    industry: DEMO_INDUSTRY,
    sources: ["siemens-tcod-2024"],
    steps: [
      { screen: "Line KPIs", href: `${LINE}/kpis`, title: "OEE from MES data", body: "ISO 22400 formulas on the line's own exports." },
      { screen: "Retrofit", href: `${FILLER}/retrofit`, title: "The retrofit", body: "What was changed on the filler." },
      { screen: "Projects", href: `${LINE}/projects`, title: "Before and after", body: "10 production days each side, and the payback from a fixed calculator." },
    ],
  },
  {
    id: "new-tech-expert-retired",
    title: "New tech, senior expert retired",
    summary: "The same fault, answered from line main with cited sources for a new tech.",
    situation: "The same E-101 stop, but the senior tech who knew this filler has retired. A new tech is on shift.",
    industry: DEMO_INDUSTRY,
    sources: ["deloitte-mi-workforce-2024", "servicemax-user-error"],
    steps: [
      { screen: "Ask the line", href: `${LINE}/ask`, title: "Ask in plain words", body: "The answer comes from line main and cites its sources. A person confirms before acting." },
      { screen: "Line main", href: `${LINE}/hub`, title: "Where the answer comes from", body: "The approved guide the answer cites." },
      { screen: "Troubleshoot", href: `${FILLER}/troubleshoot`, title: "The manual page", body: "The second cited source: the manual's fault table." },
    ],
  },
];

const demo: SourceRef = { kind: "demo" };
const bm = (id: string): SourceRef => ({ kind: "benchmark", id });
const usd = (n: number) => `$${Math.round(n).toLocaleString("en-US")}`;

/** Mean OEE after minus mean OEE before, in points, to one decimal. */
export function oeeGain(before: readonly number[], after: readonly number[]): number {
  if (!before.length || !after.length) throw new Error("OEE gain needs production days on both sides");
  const mean = (xs: readonly number[]) => xs.reduce((a, b) => a + b, 0) / xs.length;
  return Math.round((mean(after) - mean(before)) * 10) / 10;
}

export const mean1 = (xs: readonly number[]) => Math.round((xs.reduce((a, b) => a + b, 0) / xs.length) * 10) / 10;

/** The story's numbers from the filler's downtime cost setting. Fixed formulas, no AI. */
export function numbersFor(id: string, costPerHour = FILLER_COST_PER_HOUR): UseCaseNumber[] {
  const saved = FIX_MINUTES_WAITING_FOR_OWNER - FIX_MINUTES_WITH_SAVED_FIX;
  switch (id) {
    case "night-shift-filler-stop":
      return [
        { key: "minutes_with", label: "Fix time with line main's saved fix", value: `${FIX_MINUTES_WITH_SAVED_FIX} min`, source: demo },
        { key: "minutes_without", label: "Fix time waiting for the owner", value: `${FIX_MINUTES_WAITING_FOR_OWNER} min`, source: demo },
        { key: "minutes_saved", label: "Minutes saved", value: `${saved} min`, source: demo },
        { key: "dollars_saved", label: `Downtime cost avoided at ${usd(costPerHour)}/h`, value: usd((saved / 60) * costPerHour), source: demo },
      ];
    case "discontinued-ethernet-bridge":
      return [
        { key: "discontinued_on", label: "1756-ENBT discontinued", value: "December 31, 2021", source: bm("rockwell-1756-enbt") },
        { key: "replacement", label: "Functional replacement to check", value: "1756-EN2T", source: bm("rockwell-1756-enbt") },
        { key: "exposure_dollars", label: `Exposure if it fails with no spare (${NO_SPARE_EXPOSURE_HOURS} h)`, value: usd(NO_SPARE_EXPOSURE_HOURS * costPerHour), source: demo },
      ];
    case "unapproved-plc-change":
      return [
        { key: "unapproved_changes", label: "Rung changes with no approved change request", value: "1", source: demo },
        { key: "requests_filed_after", label: "Change requests filed after the fact", value: "1", source: demo },
      ];
    case "retrofit-proves-itself": {
      const gain = oeeGain(OEE_BEFORE, OEE_AFTER);
      const perDay = (gain / 100) * PLANNED_HOURS_PER_DAY * costPerHour;
      return [
        { key: "oee_gain_points", label: `OEE ${mean1(OEE_BEFORE)}% to ${mean1(OEE_AFTER)}%`, value: `+${gain} points`, source: demo },
        { key: "days_each_side", label: "Production days each side", value: `${OEE_BEFORE.length}`, source: demo },
        { key: "payback_days", label: `Payback on ${usd(RETROFIT_COST)}`, value: `${(Math.round((RETROFIT_COST / perDay) * 10) / 10).toFixed(1)} production days`, source: demo },
      ];
    }
    case "new-tech-expert-retired":
      return [
        { key: "minutes_with", label: "Fix time from line main's cited answer", value: `${FIX_MINUTES_WITH_SAVED_FIX} min`, source: demo },
        { key: "cited_sources", label: "Sources cited in the answer", value: "2", source: demo },
      ];
    default:
      throw new Error(`Unknown use case ${id}`);
  }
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
