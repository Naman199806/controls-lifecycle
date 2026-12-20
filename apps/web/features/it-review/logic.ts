/** Pure helpers for the IT self-check and the trust request form (brief 276). */
import type { CheckStatus, SelfCheck, SelfCheckItem, TrustRequestIn } from "./types";

type Tone = "neutral" | "accent" | "success" | "danger" | "info";

const STATUS: Record<CheckStatus, { label: string; tone: Tone }> = {
  ok: { label: "OK", tone: "success" },
  warn: { label: "Look at this", tone: "info" },
  fail: { label: "Fix this", tone: "danger" },
  unknown: { label: "Can't tell", tone: "neutral" },
};

export const statusBadge = (s: CheckStatus) => STATUS[s] ?? STATUS.unknown;

/** One sentence for the top of the page. Never calls an unmeasured check fine. */
export function overallLine(c: SelfCheck): string {
  const n = (s: CheckStatus) => c.checks.filter((x) => x.status === s).length;
  if (c.checks.length === 0) return "No checks ran.";
  if (n("fail") > 0) return `${n("fail")} of ${c.checks.length} checks need fixing.`;
  if (n("warn") > 0) return `${n("warn")} of ${c.checks.length} checks need a look; none failed.`;
  if (n("unknown") > 0) return `${n("ok")} of ${c.checks.length} checks passed; ${n("unknown")} could not be measured here.`;
  return `All ${c.checks.length} checks passed.`;
}

/** Failures first, then warnings, unknowns, and passes; the server order within each group. */
export function sortChecks(items: SelfCheckItem[]): SelfCheckItem[] {
  const rank: Record<CheckStatus, number> = { fail: 0, warn: 1, unknown: 2, ok: 3 };
  return items.map((c, i) => ({ c, i })).sort((a, b) => rank[a.c.status] - rank[b.c.status] || a.i - b.i).map((x) => x.c);
}

const EMAIL = /^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$/;

/** Field errors for the questionnaire request form; empty when it can be sent. */
export function validateTrustRequest(f: Pick<TrustRequestIn, "name" | "email" | "company" | "note">): Partial<Record<"name" | "email" | "company" | "note", string>> {
  const e: Partial<Record<"name" | "email" | "company" | "note", string>> = {};
  if (!f.name.trim()) e.name = "Tell us your name";
  if (!f.company.trim()) e.company = "Tell us your company";
  if (!EMAIL.test(f.email.trim())) e.email = "Use a work email address we can reply to";
  if (f.note.length > 1000) e.note = "Keep the note under 1000 characters";
  return e;
}
