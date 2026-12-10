/** Sample candidates for the demo line (line-a1), offline only. Synthetic: no customer data. */
import type { CandidateList } from "./types";

const RULE_ID = "sop_from_fix.repeat_fix.v1";
const RULE_SOURCE = "Racklore rule sop_from_fix.repeat_fix.v1 (brief 158): the same fault on the same machine fixed the "
  + "same way (the same part fitted, or the same confirmed job summary) at least 3 times in 183 days, with no SOP for "
  + "that machine and fault yet. A method that worked more than once on that machine is the one to standardise (TWI "
  + "Job Instruction: standardise the method that works; an engineer approves it).";

export const DEMO_CANDIDATES: CandidateList = {
  rule_id: RULE_ID, rule_source: RULE_SOURCE, min_fixes: 3, window_days: 183,
  items: [
    {
      machine_id: "m-a1-filler", machine_name: "Filler PLC cell", line_id: "line-a1", fault_code: "F-214", way: "part",
      way_value: "REG-30-03", count: 4, first_at: "2026-07-14T03:20:00Z", last_at: "2026-12-04T22:40:00Z",
      median_minutes: 35, has_loto: true, rule_id: RULE_ID, rule_source: RULE_SOURCE,
      reason: "Fault F-214 fixed with part REG-30-03 4 times between 2026-07-14 and 2026-12-04, and this machine has no SOP for it yet.",
      fixes: [
        { id: "inc:demo-f214-4", source: "incident", title: "Filler stops on low air pressure", fixed_at: "2026-12-04T22:40:00Z", minutes: 30, parts: ["REG-30-03"], href: "/incidents/demo-f214-4" },
        { id: "inc:demo-f214-3", source: "incident", title: "Low air at the filler valves", fixed_at: "2026-10-19T05:10:00Z", minutes: 40, parts: ["REG-30-03"], href: "/incidents/demo-f214-3" },
        { id: "wo:demo-wo-8812", source: "work_order", title: "Replaced air regulator on filler", fixed_at: "2026-08-30T14:00:00Z", minutes: 35, parts: ["REG-30-03"], href: null },
        { id: "inc:demo-f214-1", source: "incident", title: "Filler stops on low air pressure", fixed_at: "2026-07-14T03:20:00Z", minutes: 55, parts: ["REG-30-03", "OR-12"], href: "/incidents/demo-f214-1" },
      ],
    },
    {
      machine_id: "mach-press", machine_name: "Cap press", line_id: "line-a1", fault_code: "E-322", way: "part",
      way_value: "PRX-12", count: 3, first_at: "2026-09-02T10:00:00Z", last_at: "2026-11-28T01:15:00Z",
      median_minutes: 25, has_loto: false, rule_id: RULE_ID, rule_source: RULE_SOURCE,
      reason: "Fault E-322 fixed with part PRX-12 3 times between 2026-09-02 and 2026-11-28, and this machine has no SOP for it yet.",
      fixes: [
        { id: "inc:demo-e322-3", source: "incident", title: "Cap press: cap-present sensor fault", fixed_at: "2026-11-28T01:15:00Z", minutes: 25, parts: ["PRX-12"], href: "/incidents/demo-e322-3" },
        { id: "inc:demo-e322-2", source: "incident", title: "Press stops, E-322", fixed_at: "2026-10-11T16:30:00Z", minutes: 20, parts: ["PRX-12"], href: "/incidents/demo-e322-2" },
        { id: "wo:demo-wo-8650", source: "work_order", title: "Replace prox sensor on cap press", fixed_at: "2026-09-02T10:00:00Z", minutes: 30, parts: ["PRX-12"], href: null },
      ],
    },
  ],
};

/** Offline, "Make this an SOP" opens the sample SOP draft (brief 95's demo data). */
export const DEMO_DRAFT_HREF = "/lines/line-a1/sops/sop-cups";
