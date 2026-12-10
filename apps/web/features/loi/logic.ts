/** Design-partner LOI logic (brief 135): labels, the founder's grouping and the draft form checks. Pure, unit-tested.
 *  The server decides status changes and reminders; this only words and orders what it returns. */
import type { Loi, LoiCriterion, LoiCriterionKey, LoiDraft, LoiIn, LoiOptions, LoiStatus } from "./types";

export const STATUS_ORDER: LoiStatus[] = ["sent", "draft", "signed", "declined", "expired"];

export const STATUS_LABEL: Record<LoiStatus, string> = {
  draft: "Draft", sent: "Sent", signed: "Signed", declined: "Declined", expired: "Expired",
};

export const STATUS_TONE: Record<LoiStatus, "neutral" | "accent" | "success" | "danger" | "info"> = {
  draft: "neutral", sent: "accent", signed: "success", declined: "danger", expired: "neutral",
};

export function deckLine(signed: number): string {
  if (signed <= 0) return "No signed LOIs yet";
  return `${signed} signed LOI${signed === 1 ? "" : "s"}`;
}

export function sinceLabel(l: Pick<Loi, "status" | "days_since_sent" | "needs_reminder">): string {
  if (l.days_since_sent == null) return "Not sent";
  const d = l.days_since_sent;
  const base = d === 0 ? "Sent today" : `${d} day${d === 1 ? "" : "s"}`;
  return l.needs_reminder ? `${base} · follow up` : base;
}

function num(v: number): string {
  return Number.isInteger(v) ? v.toLocaleString("en-US") : String(v);
}

export function criterionText(c: LoiCriterion, o: LoiOptions): string {
  const spec = o.criteria.find((x) => x.key === c.key);
  return spec ? spec.sentence.replace("{target}", num(c.target)) : `${c.key}: ${num(c.target)}`;
}

export type LoiAction = "edit" | "send" | "email" | "signed" | "declined" | "expired" | "link";

export function actionsFor(s: LoiStatus): LoiAction[] {
  switch (s) {
    case "draft": return ["edit", "send", "declined"];
    case "sent": return ["email", "signed", "declined", "expired", "link"];
    case "expired": return ["send", "signed", "declined"];
    case "signed": return ["link"];
    default: return [];
  }
}

export function usd(v: number): string {
  return `$${v.toLocaleString("en-US")}`;
}

export function parsePrice(raw: string): number | null {
  const t = raw.trim().replace(/^\$/, "").replace(/,/g, "");
  if (!/^\d{1,8}$/.test(t)) return null;
  const n = Number(t);
  return n <= 10_000_000 ? n : null;
}

export function emptyDraft(o: LoiOptions, pilotStart: string): LoiDraft {
  return { plant_name: "", contact_name: "", contact_title: "", contact_email: "", line_name: "", pilot_start: pilotStart,
    price: String(o.published_price), notes: "", criteria: {} };
}

export function draftFrom(l: Loi): LoiDraft {
  const criteria: LoiDraft["criteria"] = {};
  for (const c of l.success_criteria) criteria[c.key] = String(c.target);
  return { plant_name: l.plant_name, contact_name: l.contact_name, contact_title: l.contact_title ?? "",
    contact_email: l.contact_email, line_name: l.line_name, pilot_start: l.pilot_start, price: String(l.price_after_pilot),
    notes: l.notes ?? "", criteria };
}

const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

export function validateDraft(d: LoiDraft, o: LoiOptions): Partial<Record<keyof LoiDraft, string>> {
  const e: Partial<Record<keyof LoiDraft, string>> = {};
  const need = (k: keyof LoiDraft, label: string) => {
    const v = String(d[k] ?? "").trim();
    if (!v) e[k] = `${label} is required`;
    else if (v.length > 200) e[k] = `${label} is at most 200 characters`;
  };
  need("plant_name", "Plant");
  need("contact_name", "Contact name");
  need("line_name", "Line");
  if (!d.contact_email.trim()) e.contact_email = "Email is required";
  else if (!EMAIL.test(d.contact_email.trim())) e.contact_email = "Enter an email address";
  if (d.contact_title.length > 200) e.contact_title = "Title is at most 200 characters";
  if (!/^\d{4}-\d{2}-\d{2}$/.test(d.pilot_start)) e.pilot_start = "Pick the start date";
  if (parsePrice(d.price) == null) e.price = "Whole dollars a year, for example 6000";
  if (d.notes.length > 4000) e.notes = "Notes are at most 4,000 characters";
  for (const spec of o.criteria) {
    const raw = (d.criteria[spec.key] ?? "").trim();
    if (!raw) continue;
    const n = Number(raw);
    if (!Number.isFinite(n) || n <= 0 || n > spec.max_target) {
      e.criteria = `${spec.label}: the target is above 0 and at most ${num(spec.max_target)}`;
      break;
    }
  }
  return e;
}

export function toLoiIn(d: LoiDraft, o: LoiOptions): LoiIn {
  const success_criteria: LoiCriterion[] = [];
  for (const spec of o.criteria) {
    const raw = (d.criteria[spec.key as LoiCriterionKey] ?? "").trim();
    if (raw) success_criteria.push({ key: spec.key, target: Number(raw) });
  }
  return { plant_name: d.plant_name.trim(), contact_name: d.contact_name.trim(),
    contact_title: d.contact_title.trim() || null, contact_email: d.contact_email.trim(), line_name: d.line_name.trim(),
    pilot_start: d.pilot_start, success_criteria, price_after_pilot: parsePrice(d.price) ?? o.published_price,
    notes: d.notes.trim() || null };
}

export function groupByStatus(all: Loi[]): { status: LoiStatus; items: Loi[] }[] {
  return STATUS_ORDER
    .map((status) => ({ status, items: all.filter((l) => l.status === status)
      .sort((a, b) => (b.days_since_sent ?? -1) - (a.days_since_sent ?? -1) || a.plant_name.localeCompare(b.plant_name)) }))
    .filter((g) => g.items.length > 0);
}

export function dateLabel(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00Z` : iso);
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
}
