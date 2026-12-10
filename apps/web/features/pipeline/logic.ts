/** Founder pipeline view helpers (brief 142). Pure: labels, grouping, filters, the deck text and form checks.
 *  The stage itself is decided by the API (store.pipeline.stage_of); `countsFrom` mirrors its counts for the offline
 *  sample only. */
import type { HandStage, PipelineCounts, Prospect, ProspectIn, ProspectKind, Stage } from "./types";

export const STAGE_ORDER: Stage[] = ["contacted", "conversation_held", "loi_sent", "loi_signed", "pilot_live", "case_study_approved", "not_now"];

export const STAGE_LABEL: Record<Stage, string> = {
  contacted: "Contacted",
  conversation_held: "Conversation held",
  loi_sent: "LOI sent",
  loi_signed: "LOI signed",
  pilot_live: "Pilot live",
  case_study_approved: "Case study approved",
  not_now: "Not now",
};

export const STAGE_TONE: Record<Stage, "neutral" | "accent" | "success" | "info"> = {
  contacted: "neutral",
  conversation_held: "info",
  loi_sent: "accent",
  loi_signed: "success",
  pilot_live: "success",
  case_study_approved: "success",
  not_now: "neutral",
};

export const KIND_LABEL: Record<ProspectKind, string> = {
  plant: "Plant",
  manufacturing_group: "Manufacturing group",
  integrator: "Integrator",
  investor_intro: "Investor intro",
};
export const KINDS = Object.keys(KIND_LABEL) as ProspectKind[];

/** What moves this prospect on, in words (the stage after "conversation held" always comes from a record). */
export function nextStep(p: Prospect): string {
  switch (p.stage) {
    case "contacted": return "Record the conversation once you have talked.";
    case "conversation_held": return p.links.loi_id ? "Mark the letter sent on the Design partners page." : "Prepare a letter of intent on the Design partners page, then link it here.";
    case "loi_sent": return "Record the signed letter on the Design partners page.";
    case "loi_signed": return p.links.plan_id ? "Starts when the pilot clock starts (after the IT review)." : "Link the pilot plan once it is set up.";
    case "pilot_live": return "Moves on when the plant approves the case study.";
    case "case_study_approved": return "Done: a plant approved its case study in writing.";
    case "not_now": return "Parked. Put it back in the pipeline when the timing changes.";
  }
}

export function groupByStage(items: Prospect[]): { stage: Stage; items: Prospect[] }[] {
  return STAGE_ORDER.map((stage) => ({
    stage,
    items: items.filter((p) => p.stage === stage).sort((a, b) => a.organisation.localeCompare(b.organisation)),
  })).filter((g) => g.items.length > 0);
}

export function matches(p: Prospect, query: string, stage: Stage | "all"): boolean {
  if (stage !== "all" && p.stage !== stage) return false;
  const q = query.trim().toLowerCase();
  if (!q) return true;
  return [p.organisation, p.person_name, p.person_role, p.city, p.state, p.source, p.notes, p.next_action]
    .some((v) => (v ?? "").toLowerCase().includes(q));
}

export function placeLabel(p: Pick<Prospect, "city" | "state">): string {
  return [p.city, p.state].filter(Boolean).join(", ");
}

export function personLabel(p: Pick<Prospect, "person_name" | "person_role">): string {
  return [p.person_name, p.person_role].filter(Boolean).join(", ");
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export function dateLabel(iso: string | null | undefined): string {
  if (!iso) return "";
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return `${MONTHS[m - 1]} ${d}, ${y}`;
}

function days(a: string, b: string): number {
  return Math.round((Date.parse(`${a.slice(0, 10)}T00:00:00Z`) - Date.parse(`${b.slice(0, 10)}T00:00:00Z`)) / 86_400_000);
}

/** "Today", "Tomorrow", "In 3 days", "2 days overdue". */
export function dueLabel(on: string | null | undefined, today: string): string {
  if (!on || !today) return "";
  const n = days(on, today);
  if (n === 0) return "Today";
  if (n === 1) return "Tomorrow";
  if (n > 1) return `In ${n} days`;
  return n === -1 ? "1 day overdue" : `${-n} days overdue`;
}

/** The text the "Copy for the deck" button puts on the clipboard: one plain line per count. */
export function deckText(lines: string[]): string {
  return lines.join("\n");
}

const n = (k: number, one: string, many: string) => `${k} ${k === 1 ? one : many}`;

/** Offline sample only: the same counts and lines the API computes from records (store.pipeline.counts). */
export function countsFrom(items: Prospect[]): { counts: PipelineCounts; lines: string[] } {
  const rank = (s: Stage) => STAGE_ORDER.indexOf(s);
  const recordRank = (p: Prospect) => {
    const l = p.links;
    if (l.case_study_status === "approved" || l.case_study_status === "published") return rank("case_study_approved");
    if (l.plan_status === "active" || l.plan_status === "ended") return rank("pilot_live");
    if (l.loi_status === "signed") return rank("loi_signed");
    if (l.loi_status && l.loi_status !== "draft") return rank("loi_sent");
    return -1;
  };
  const by_stage: Record<string, number> = Object.fromEntries(STAGE_ORDER.map((s) => [s, 0]));
  for (const p of items) by_stage[p.stage] += 1;
  const counts: PipelineCounts = {
    prospects: items.length,
    conversations_held: items.filter((p) => p.conversation_on != null || recordRank(p) >= rank("loi_sent")).length,
    lois_sent: items.filter((p) => !!p.links.loi_status && p.links.loi_status !== "draft").length,
    lois_signed: items.filter((p) => p.links.loi_status === "signed").length,
    pilots_live: items.filter((p) => p.links.plan_status === "active").length,
    pilots_completed: items.filter((p) => p.links.plan_status === "ended").length,
    case_studies_approved: items.filter((p) => p.links.case_study_status === "approved" || p.links.case_study_status === "published").length,
    by_stage,
  };
  const lines = [
    n(counts.conversations_held, "conversation held with a plant or manufacturing group", "conversations held with plants and manufacturing groups"),
    n(counts.lois_sent, "letter of intent sent", "letters of intent sent"),
    n(counts.lois_signed, "letter of intent signed", "letters of intent signed"),
    n(counts.pilots_live, "pilot live", "pilots live"),
    ...(counts.pilots_completed ? [n(counts.pilots_completed, "pilot completed", "pilots completed")] : []),
    n(counts.case_studies_approved, "case study approved in writing by the plant", "case studies approved in writing by the plants"),
  ];
  return { counts, lines };
}

/* ---------- the prospect form ---------- */

export interface ProspectDraft {
  organisation: string;
  kind: ProspectKind;
  person_name: string;
  person_role: string;
  city: string;
  state: string;
  source: string;
  notes: string;
  next_action: string;
  next_action_on: string;
}

export function emptyDraft(): ProspectDraft {
  return { organisation: "", kind: "plant", person_name: "", person_role: "", city: "", state: "", source: "", notes: "", next_action: "", next_action_on: "" };
}

export function draftFrom(p: Prospect): ProspectDraft {
  return {
    organisation: p.organisation, kind: p.kind, person_name: p.person_name ?? "", person_role: p.person_role ?? "",
    city: p.city ?? "", state: p.state ?? "", source: p.source ?? "", notes: p.notes ?? "",
    next_action: p.next_action ?? "", next_action_on: p.next_action_on ?? "",
  };
}

/** The request body, or the first problem in words. */
export function toBody(d: ProspectDraft): { body: ProspectIn } | { error: string } {
  const t = (v: string) => v.trim() || null;
  if (!d.organisation.trim()) return { error: "Add the organisation's name." };
  if (d.next_action_on && !d.next_action.trim()) return { error: "Say what the next action is, or clear its date." };
  return {
    body: {
      organisation: d.organisation.trim(), kind: d.kind, person_name: t(d.person_name), person_role: t(d.person_role),
      city: t(d.city), state: t(d.state), source: t(d.source), notes: t(d.notes), next_action: t(d.next_action),
      next_action_on: d.next_action_on || null,
    },
  };
}

export function isHandStage(s: Stage): s is HandStage {
  return s === "contacted" || s === "conversation_held";
}
