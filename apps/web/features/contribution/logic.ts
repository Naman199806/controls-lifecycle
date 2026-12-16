/** Pure helpers for the contribution pages (brief 229). Nothing here orders or compares people by a number. */
import type { Contribution, Metric } from "./types";

export const GROUPS: [string, string][] = [
  ["wins", "Verified wins"], ["goals", "Goals and follow-through"], ["work", "Work done"], ["skills", "Skills and coverage"],
];
export const MODE_LABEL = { off: "Off", direct_reports: "Direct reports only", chain: "The whole reporting chain" } as const;
export const ACCESS_LABEL: Record<string, string> = {
  viewed_record: "Viewed the record", viewed_one_pager: "Viewed the one-pager", exported: "Exported the one-pager",
};

export const grouped = (metrics: Metric[]) =>
  GROUPS.map(([key, title]) => ({ key, title, metrics: metrics.filter((m) => m.group === key) })).filter((g) => g.metrics.length);

/** The last six quarters and last two years, newest first. */
export function periodOptions(today: Date): { key: string; label: string }[] {
  let year = today.getUTCFullYear();
  let q = Math.floor(today.getUTCMonth() / 3) + 1;
  const out: { key: string; label: string }[] = [];
  for (let i = 0; i < 6; i++) {
    out.push({ key: `${year}-Q${q}`, label: `Q${q} ${year}` });
    q -= 1;
    if (q === 0) { q = 4; year -= 1; }
  }
  const now = today.getUTCFullYear();
  return [...out, { key: String(now), label: `Year ${now}` }, { key: String(now - 1), label: `Year ${now - 1}` }];
}

const pct = (v: number | null | undefined) => (v == null ? "no data yet" : `${Math.round(v * 100)}%`);

/** The short context shown beside each number: workload and how hard their lines are against the plant. */
export function contextShort(c: Contribution["context"]): string {
  const work = `${c.workload.open_items} open, ${c.workload.lines_owned} line${c.workload.lines_owned === 1 ? "" : "s"} owned`;
  return [work, ...c.lines.map((l) => `${l.name} OEE ${pct(l.baseline_oee)} vs plant ${pct(l.plant_oee)}`)].join(" · ");
}
