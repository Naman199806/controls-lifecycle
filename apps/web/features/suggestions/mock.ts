/** Synthetic inbox for mock mode (no API configured): two lines, one card of each kind. Same shapes and texts as
 *  the API's rules produce (rules.suggestions); ids are fixed, dates are relative to when the mock is seeded. */
import type { Suggestion, SuggestionCounts, SuggestionKind, SuggestionPage } from "./types";

const L3 = "00000000-0000-4000-8000-000000000013";
const L1 = "00000000-0000-4000-8000-000000000011";
const FILLER = "00000000-0000-4000-8000-0000000000f1";
const CAPPER = "00000000-0000-4000-8000-0000000000c2";

function card(n: number, line: [string, string], kind: SuggestionKind, kindLabel: string, created: string,
  rest: Pick<Suggestion, "title" | "why" | "citations" | "action" | "rule">): Suggestion {
  return {
    id: `00000000-0000-7000-8000-${String(n).padStart(12, "0")}`, line_id: line[0], line_name: line[1], kind,
    kind_label: kindLabel, status: "open", reject_reason: null, expired_reason: null, decided_at: null,
    expires_at: new Date(Date.parse(created) + 21 * DAY).toISOString(), last_seen_at: created, created_at: created, ...rest,
  };
}

const DAY = 86_400_000;

export function seedSuggestions(now: number = Date.now()): Suggestion[] {
  const ago = (days: number) => new Date(now - days * DAY - 3_600_000).toISOString();
  const line3: [string, string] = [L3, "Bottling line 3"];
  const line1: [string, string] = [L1, "Canning line 1"];
  return [
    card(6, line3, "repeat_stop", "Repeat stops", ago(0), {
      title: "Open a problem report: E-101 on Filler",
      why: "E-101 stopped Filler 4 times in the last 30 days; 3 of them came back within 14 days of the one before.",
      citations: [
        { ref: "downtime_event:8812", label: "Stop on Dec 30 02:14" }, { ref: "downtime_event:8840", label: "Stop on Jan 6 11:02" },
        { ref: "downtime_event:8851", label: "Stop on Jan 8 07:40" }, { ref: "downtime_event:8866", label: "Stop on Jan 10 22:31" },
      ],
      action: { label: "Open an incident", href: `/incidents/new?machine=${FILLER}&code=E-101&source=machine` },
      rule: "Repeat stop: same machine, same fault code, at most 14 days after the one before (rules.impact, brief 140). 2 or more repeats in 30 days suggest a problem report (brief 89).",
    }),
    card(5, line3, "week_change", "What changed this week", ago(0), {
      title: "Downtime up on Filler: E-101 (40 to 105 min)",
      why: "E-101 on Filler: 3 stops this week, 40 to 105 minutes against the week before. Came after: PLC change on Filler (rung 14) on Jan 5.",
      citations: [
        { ref: "plc_change:3f2a", label: "PLC change on Filler (rung 14) (Jan 5)" },
        { ref: "downtime_event:8851", label: "Stop on Jan 8 07:40" }, { ref: "downtime_event:8866", label: "Stop on Jan 10 22:31" },
      ],
      action: { label: "Open the stop history", href: `/machines/${FILLER}/history` },
      rule: "This week against the week before (rules.kpi.pareto): at least 3 stops and a rise of 30% or 60 minutes (brief 157's threshold).",
    }),
    card(4, line3, "pm_change", "PM to change", ago(0), {
      title: "Shorten PM on Capper: Replace chuck inserts (60 to 30 days)",
      why: "Wear-out failures: the interval at 90% reliability is 31 days.",
      citations: [
        { ref: "pm_recommendation:77a1", label: "PM recommendation (PM-R3)" },
        { ref: "work_order:wo-4410", label: "2026-11-02 WO 4410: chuck inserts worn" },
        { ref: "work_order:wo-4502", label: "2026-12-04 WO 4502: caps loose, inserts replaced" },
      ],
      action: { label: "Review the PM change", href: `/machines/${CAPPER}/pm?view=recommendations&rec=77a1` },
      rule: "PM optimiser recommendation with enough failure data (rules.reliability, brief 94).",
    }),
    card(3, line1, "spare_at_risk", "Spare at risk", ago(7), {
      title: "Buy 1 more 1756-L61/B (critical)",
      why: "0 on the shelf against a target of 1: Discontinued, so the target is raised.",
      citations: [{ ref: "device:plc-1", label: "Main PLC on Seamer" }],
      action: { label: "Open spares", href: "/spares?catalog=1756-L61%2FB" },
      rule: "Spares rule (rules.spares, brief 61): priority critical or high with a shortfall, for a part installed on this line.",
    }),
  ];
}

export interface MockSuggestionsDb { items: Suggestion[] }

function counts(db: MockSuggestionsDb): SuggestionCounts {
  const c: SuggestionCounts = { all: 0, repeat_stop: 0, pm_change: 0, spare_at_risk: 0, week_change: 0 };
  for (const x of db.items) if (x.status === "open") { c.all += 1; c[x.kind] += 1; }
  return c;
}

function find(db: MockSuggestionsDb, id: string): Suggestion {
  const x = db.items.find((i) => i.id === id);
  if (!x) throw new Error("Suggestion not found");
  if (x.status !== "open") throw new Error(`This suggestion is ${x.status}, not open`);
  return x;
}

export const mockSuggestions = {
  page(db: MockSuggestionsDb): SuggestionPage {
    return { items: db.items.filter((x) => x.status === "open"), next_cursor: null, counts: counts(db) };
  },
  accept(db: MockSuggestionsDb, id: string) {
    const x = find(db, id);
    x.status = "accepted";
    x.decided_at = new Date().toISOString();
    return { item: { ...x }, href: x.action.href };
  },
  reject(db: MockSuggestionsDb, id: string, reason: string): Suggestion {
    const x = find(db, id);
    x.status = "rejected";
    x.reject_reason = reason;
    x.decided_at = new Date().toISOString();
    return { ...x };
  },
};
