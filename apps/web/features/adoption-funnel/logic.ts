/** Funnel maths for the adoption funnel (brief 192). Pure functions; nothing here decides anything about a part. */
import { STEPS, type EaseAnswer, type EaseTrigger, type FunnelEvent, type FunnelFilter, type StepCount, type StepKey, type StuckAccount } from "./types";

const DAY = 86_400_000;

export function inWindow(events: FunnelEvent[], f: FunnelFilter): FunnelEvent[] {
  const end = f.now.getTime();
  const start = end - (f.days ?? 30) * DAY;
  return events.filter((e) => {
    const t = Date.parse(e.at);
    return t >= start && t <= end && (!f.plant || e.plant === f.plant) && (!f.role || e.role === f.role);
  });
}

function accountsByStep(events: FunnelEvent[]): Map<StepKey, Set<string>> {
  const m = new Map<StepKey, Set<string>>(STEPS.map((s) => [s.key, new Set<string>()]));
  for (const e of events) m.get(e.step)?.add(e.account);
  return m;
}

/** Distinct accounts per step in the window, with the share kept from the step before and how many dropped. */
export function funnel(events: FunnelEvent[], f: FunnelFilter): StepCount[] {
  const by = accountsByStep(inWindow(events, f));
  let prev: number | null = null;
  return STEPS.map((s) => {
    const count = by.get(s.key)!.size;
    const kept: number | null = prev ? Math.min(1, count / prev) : null;
    const dropped = prev ? Math.max(0, prev - count) : 0;
    prev = count;
    return { key: s.key, label: s.label, count, kept, dropped };
  });
}

export function funnelBy(events: FunnelEvent[], field: "plant" | "role", f: FunnelFilter): { key: string; counts: number[] }[] {
  const win = inWindow(events, f);
  const keys = [...new Set(win.map((e) => e[field]))].sort();
  return keys.map((key) => ({ key, counts: funnel(win.filter((e) => e[field] === key), { ...f, plant: undefined, role: undefined }).map((s) => s.count) }));
}

/** Accounts that reached `step` but not the next one. Role, plant and line only, never a name. */
export function stuckAt(events: FunnelEvent[], step: StepKey, f: FunnelFilter): StuckAccount[] {
  const i = STEPS.findIndex((s) => s.key === step);
  const next = STEPS[i + 1]?.key;
  if (!next) return [];
  const win = inWindow(events, f);
  const reachedNext = new Set(win.filter((e) => e.step === next).map((e) => e.account));
  const out = new Map<string, StuckAccount>();
  for (const e of win) {
    if (e.step !== step || reachedNext.has(e.account)) continue;
    const old = out.get(e.account);
    if (!old || e.at > old.lastAt) out.set(e.account, { account: e.account, role: e.role, plant: e.plant, line: e.line, lastAt: e.at });
  }
  return [...out.values()].sort((a, b) => a.lastAt.localeCompare(b.lastAt));
}

/** The one gate for recording: off records nothing; a step is recorded once per account. */
export function shouldRecord(on: boolean, existing: FunnelEvent[], e: FunnelEvent): boolean {
  if (!on) return false;
  return !existing.some((x) => x.tenant === e.tenant && x.account === e.account && x.step === e.step);
}

export const validScore = (n: number): boolean => Number.isInteger(n) && n >= 1 && n <= 5;

export function easeSummary(answers: EaseAnswer[]): Record<EaseTrigger, { count: number; average: number | null; comments: number }> {
  const one = (t: EaseTrigger) => {
    const a = answers.filter((x) => x.trigger === t);
    return { count: a.length, average: a.length ? a.reduce((n, x) => n + x.score, 0) / a.length : null, comments: a.filter((x) => x.comment.trim()).length };
  };
  return { first_upload: one("first_upload"), first_fix_logged: one("first_fix_logged") };
}

export const ROLE_LABEL: Record<string, string> = {
  owner: "Line owners", engineer: "Engineers", maintenance: "Maintenance", operator: "Operators", viewer: "Viewers", other: "Other",
};
export const roleLabel = (r: string): string => ROLE_LABEL[r] ?? r;

export function pct(x: number | null): string { return x == null ? "—" : `${Math.round(x * 100)}%`; }

export function dayAgo(iso: string, now: Date): string {
  const d = Math.floor((now.getTime() - Date.parse(iso)) / DAY);
  return d <= 0 ? "today" : d === 1 ? "1 day ago" : `${d} days ago`;
}
