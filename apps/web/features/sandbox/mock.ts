/** Offline stand-in (no API configured): same shapes as the real sandbox, same fictional plant. */
import type { AskResult, Cockpit, SandboxSession, Step, StepId } from "./types";

const WOS = [
  { label: "Work order WO-20931", file: "cmms_work_orders.csv", locator: "WO-20931", quote: "drive 3 tripped again F4 or F04?? reset at panel ran ok after" },
  { label: "Work order WO-20988", file: "cmms_work_orders.csv", locator: "WO-20988", quote: "undervoltage fault during startup, line sag? Dave thinks the feeder" },
  { label: "Work order WO-21102", file: "cmms_work_orders.csv", locator: "WO-21102", quote: "F004 again 2nd shift. DC bus looks low on display. replaced nothing" },
];
const ROWS = [
  { row: 5, raw_catalog: "22B-D012N104", catalog: "22B-D012N104", qty: 0, bin: "A-3", description: "Drive 3 - 5.5kW AC drive", area: "Filler", needs_cleanup: false },
  { row: 13, raw_catalog: "22b-d012n104", catalog: "22B-D012N104", qty: 0, bin: "loose on shelf", description: "Drive 3 5.5kw (spare??)", area: "Labeler", needs_cleanup: true },
];
const SPARE = { catalog: "22B-D012N104", on_hand: 0, lifecycle: "discontinued", summary: "The storeroom sheet lists 2 rows for it (one with a typo in the catalog number) and 0 on hand.", rows: ROWS };

const STEPS: Record<StepId, Step> = {
  fault: { step: "fault", title: "A fault happens", headline: "Filler 2: Drive 3 trips on F004 UnderVoltage", next: "fix", spare: null, citations: WOS,
    body: "The line stops. Maintenance has seen this before, but every write-up spells it differently (F4, F04, F004, 'undervoltage'). We matched them to one fault code." },
  fix: { step: "fix", title: "The fix, cited", headline: "Fix for F004 on Drive 3", next: "no-spare", spare: SPARE,
    body: "F004 on Drive 3 means the DC bus fell too low. Measure the supply at the drive input during start-up and check power terminal torque; the same fault is in two earlier work orders.",
    citations: [
      { label: "PLC rung", file: "plc/FILLER2_MAIN_export.txt", locator: "rung 15", quote: "RUNG 15 ; Drive 3 fault latch, resets only from the panel XIC(DRV3_FLT) OTL(Drive3_Latched)" },
      { label: "Manual", file: "manuals/ac_drive_22b_excerpt.md", locator: "page 112", quote: "The DC bus voltage fell below the minimum for longer than the trip delay." },
      WOS[0]] },
  "no-spare": { step: "no-spare", title: "The drive with no spare", headline: "22B-D012N104 is discontinued and there is no spare on the shelf", next: "cockpit", spare: SPARE,
    body: "The storeroom sheet lists 2 rows for it (one with a typo in the catalog number) and 0 on hand. Successor needs different control wiring and a parameter conversion; a person must review the swap. This is not a compatibility verdict: a person reviews it.",
    citations: [{ label: "Lifecycle", file: "manuals/ac_drive_22b_excerpt.md", locator: "page 131", quote: "The documented successor family needs a different control wiring and a parameter conversion." }] },
  cockpit: { step: "cockpit", title: "The cockpit", headline: "Your line at a glance", next: null, spare: null, citations: [],
    body: "Open the cockpit to see what the import found, what it cleaned up and what still needs a person." },
};

let started = Date.now();
let visited: StepId[] = [];
let asks = 20;

export function mockCreate(): SandboxSession { started = Date.now(); visited = []; asks = 20; return mockSession(); }
export function mockSession(): SandboxSession {
  return { plant: "Riverside Packaging", line: "Line 2", synthetic: true, expires_at: new Date(started + 86_400_000).toISOString(),
    seconds_left: Math.max(0, 86_400 - Math.floor((Date.now() - started) / 1000)), steps: ["fault", "fix", "no-spare", "cockpit"], visited, asks_left: asks, token: "sbx_offline" };
}
export function mockStep(id: StepId): Step { if (!visited.includes(id)) visited = [...visited, id]; return STEPS[id]; }
export function mockCockpit(): Cockpit {
  return { plant: "Riverside Packaging", line: "Line 2",
    machines: [{ name: "Filler 2", status: "fault history", open_issue: "F004 on Drive 3" }, { name: "Capper", status: "ok", open_issue: null }, { name: "Labeler", status: "ok", open_issue: null }],
    counts: { spare_rows: 9, work_orders: 5, work_orders_for_drive_3: 3, rows_cleaned_up: 6, parts_with_no_spare: 1, discontinued_parts: 1 },
    cleanup_notes: ["Row 13: '22b-d012n104' read as 22B-D012N104", "Row 9: '100-C23D10' quantity 'two' read as 2"],
    open_questions: ["22B-D012N104 is discontinued with 0 on hand: a person decides the plan.", "Tag Conv_in_OK looks unused (rung 16): confirm before deleting."] };
}
export function mockAsk(q: string): AskResult {
  if (asks <= 0) throw new Error("This sandbox has used its questions.");
  asks -= 1;
  const t = q.toLowerCase();
  const answer = /spare|stock|replace/.test(t) ? "The storeroom sheet shows 0 of 22B-D012N104 on hand, and the part is discontinued (manual p.131). A person must review any successor."
    : /rung|plc|tag/.test(t) ? "DRV3_FLT feeds rung 15, which latches Drive3_Latched."
    : /f004|undervoltage|drive|fault/.test(t) ? "F004 is UnderVoltage. Check the supply at the drive input during start-up, then power terminal torque (manual p.112)."
    : "This sample only knows about Filler 2, Drive 3 and its spare.";
  return { answer, canned: true, asks_left: asks, note: "Sample answers only. A person decides what is safe to install." };
}
