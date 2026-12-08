/** Offline references: same shapes and rules as the API (mirrored in ./logic), synthetic data, kept in memory for
 *  the session. The seed is one ended sample pilot with confirmed results and NO story: nothing is pre-approved and no
 *  customer is invented. Drafts use the fixed template (no AI offline). */
import { ApiError } from "../../lib/api/client";
import { canMove, editable, PROGRAM, storyChecks } from "./logic";
import type { EndedPilot, ReferenceCall, ReferenceCallIn, References, Story, StoryDraft, StoryMetric, StoryPatch, StoryStatus } from "./types";

export interface MockReferencesDb {
  pilots: (EndedPilot & { metrics: StoryMetric[]; goals: string[] })[];
  stories: Story[];
  call: ReferenceCall | null;
  seq: number;
}

const now = () => new Date().toISOString();
const bad = (msg: string, status = 422) => new ApiError(status === 409 ? "STORE_INVALID_TRANSITION" : "STORE_INVALID_INPUT", msg, status, null);

export function seedReferences(): MockReferencesDb {
  const confirmed = "2027-01-28T15:00:00Z";
  // Results recorded on the sample pilot; only the confirmed ones become story facts.
  const recorded = [
    { id: "r1", label: "Found 3 discontinued parts with no spare on the shelf", value: 3, unit: "parts", confirmed_at: confirmed },
    { id: "r2", label: "Not confirmed: a stop that may have been avoided", value: 5, unit: "hours", confirmed_at: null },
  ];
  const metrics: StoryMetric[] = recorded.filter((r) => r.confirmed_at).map((r) => ({
    key: `result:${r.id}`, label: r.label, value: r.value, unit: r.unit, source: `pilot_result:${r.id}`,
    evidence: ["sample:line-health-report"], confirmed_at: r.confirmed_at,
  }));
  metrics.push({ key: "criterion:discontinued_no_spare", label: "Flags at least 3 discontinued or end-of-life parts with no spare on the shelf",
    value: 3, unit: "parts", target: 3, met: true, source: "pilot_criteria:discontinued_no_spare", evidence: ["pilot_result:r1"], confirmed_at: confirmed });
  metrics.push({ key: "plan:days", label: "Pilot length", value: 30, unit: "days", source: "plan:sample-pilot", evidence: ["plan:sample-pilot"] });
  return {
    pilots: [{ plan_id: "sample-pilot", plant_id: "sample-plant", start_date: "2027-01-04", end_date: "2027-02-02", stories: 0,
      metrics, goals: ["Find parts with no spare before they stop the line"] }],
    stories: [], call: null, seq: 0,
  };
}

function find(db: MockReferencesDb, id: string): Story {
  const s = db.stories.find((x) => x.id === id);
  if (!s) throw bad(`reference story ${id} not found`, 404);
  return s;
}

function save(db: MockReferencesDb, next: Story): Story {
  const who = next.anonymised ? next.anonymised_label : next.display_name;
  const s = { ...next, who, public: next.status === "approved", updated_at: now() };
  db.stories = db.stories.map((x) => (x.id === s.id ? s : x));
  return s;
}

function move(db: MockReferencesDb, id: string, to: StoryStatus, extra: Partial<Story> = {}): Story {
  const cur = find(db, id);
  if (!canMove(cur.status, to)) throw bad(`a ${cur.status} story cannot become ${to}; it can become: ${["draft", "plant_review", "approved", "withdrawn"].filter((x) => canMove(cur.status, x as StoryStatus)).join(", ") || "nothing"}`, 409);
  return save(db, { ...cur, ...extra, status: to });
}

export const mockReferences = {
  page(db: MockReferencesDb): References {
    return {
      program: PROGRAM,
      stories: [...db.stories].reverse(),
      call: db.call,
      ended_pilots: db.pilots.map((p) => ({ plan_id: p.plan_id, plant_id: p.plant_id, start_date: p.start_date, end_date: p.end_date,
        stories: db.stories.filter((s) => s.plan_id === p.plan_id).length })),
    };
  },

  draft(db: MockReferencesDb, planId: string): StoryDraft {
    const p = db.pilots.find((x) => x.plan_id === planId);
    if (!p) throw bad(`plan ${planId} not found`, 404);
    const confirmed = p.metrics.filter((m) => /^pilot_(result|criteria):/.test(m.source));
    if (!confirmed.length) throw bad("the pilot has no confirmed result yet; a person confirms results first", 409);
    const fmt = (m: StoryMetric) => `${m.label}: ${m.value} ${m.unit ?? ""}`.trim() + (m.target != null ? ` (target ${m.target}, ${m.met ? "met" : "not met"})` : "");
    const story: Story = {
      id: `story-${++db.seq}`, plan_id: planId, status: "draft", anonymised: true, anonymised_label: null, display_name: null,
      who: null, title: "What a 30-day pilot found on one line",
      problem: p.goals.length ? `Goals agreed at the start: ${p.goals.join("; ")}.` : "",
      found: `Confirmed results: ${confirmed.map(fmt).join("; ")}.`, quote: null, quote_by: null, metrics: p.metrics,
      ai_model: null, approved_by_name: null, approved_at: null, withdrawn_at: null, created_at: now(), updated_at: now(),
      public: false, label: "Worded from confirmed pilot results only. The plant edits, chooses named or anonymised, and approves.",
    };
    db.stories.push(story);
    return { story, ai_status: "skipped", ai_message: "Sample data: drafted from fixed templates (no AI offline)." };
  },

  patch(db: MockReferencesDb, id: string, body: StoryPatch): Story {
    const cur = find(db, id);
    if (!editable(cur.status)) throw bad(`a ${cur.status} story cannot be edited; withdraw it and draft a new one`, 409);
    const clean = Object.fromEntries(Object.entries(body).map(([k, v]) => [k, typeof v === "string" && !v.trim() && k !== "problem" && k !== "found" ? null : v]));
    const next = { ...cur, ...clean } as Story;
    if (next.quote && !next.quote_by) throw bad("a quote needs who said it (a role, e.g. \"Maintenance manager\")");
    return save(db, next);
  },

  submit(db: MockReferencesDb, id: string): Story {
    const cur = find(db, id);
    if (cur.status === "draft") {
      const why = storyChecks(cur, "submit");
      if (why.length) throw bad(why[0]);
    }
    return move(db, id, "plant_review");
  },

  sendBack: (db: MockReferencesDb, id: string) => move(db, id, "draft"),

  approve(db: MockReferencesDb, id: string, name: string): Story {
    const cur = find(db, id);
    if (!name.trim()) throw bad("the approver's name is required");
    if (cur.status === "plant_review") {
      const why = storyChecks(cur, "approve");
      if (why.length) throw bad(why[0]);
    }
    return move(db, id, "approved", { approved_by_name: name.trim(), approved_at: now() });
  },

  withdraw: (db: MockReferencesDb, id: string) => move(db, id, "withdrawn", { withdrawn_at: now() }),

  setCall(db: MockReferencesDb, body: ReferenceCallIn): ReferenceCall {
    db.call = { id: "call-1", story_id: body.story_id, contact_name: body.contact_name.trim(), contact_role: body.contact_role.trim(),
      contact_email: body.contact_email?.trim() || null, consent_by_name: body.consent_by_name.trim(), consented_at: now(),
      availability: body.availability.trim(), max_calls_per_quarter: body.max_calls_per_quarter, status: "active", updated_at: now() };
    return db.call;
  },

  callStatus(db: MockReferencesDb, status: ReferenceCall["status"]): ReferenceCall {
    if (!db.call) throw bad("no reference call agreement yet", 404);
    db.call = { ...db.call, status, updated_at: now() };
    return db.call;
  },
};
