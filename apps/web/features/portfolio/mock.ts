/** Offline sample of the portfolio (brief 301): three plants. Sample figures, not from any plant. */
import type { Mark, Portfolio, PortfolioLine, PortfolioPlant } from "./types";

const DEFINITION = "kpi-library-3f9a21c4";
const FRESH = "2026-12-14T09:10:00Z";
const STALE = "2026-12-08T06:00:00Z";

function trend(end: number, step: number, n: number): number[] {
  return Array.from({ length: n }, (_, i) => Math.round((end - step * (n - 1 - i)) * 1000) / 1000);
}
const change = (t: (number | null)[]) => (t[0] == null || t[t.length - 1] == null ? null : Math.round(((t[t.length - 1] as number) - (t[0] as number)) * 1000) / 10);

type Seed = { plant: [string, string]; id: string; name: string; oee: number | null; step: number; loss: [string, number] | null;
  critical?: number; marks?: Mark[]; fresh?: "fresh" | "stale"; definition?: string };

function line(s: Seed, weeks: 4 | 13): PortfolioLine {
  const t = s.oee == null ? Array<number | null>(weeks).fill(null) : trend(s.oee, s.step, weeks);
  const marks = s.marks ?? [];
  return {
    plant_id: s.plant[0], plant_name: s.plant[1], line_id: s.id, line_name: s.name, sample: true, comparable: marks.length === 0,
    rank: null, marks, oee: s.oee, trend: t, change_points: change(t), top_loss: s.loss ? { label: s.loss[0], minutes: s.loss[1] } : null,
    critical_open: s.critical ?? 0, freshness: s.fresh ?? "fresh", last_data_at: s.fresh === "stale" ? STALE : FRESH,
    definition_id: s.definition ?? DEFINITION,
  };
}

const AK: [string, string] = ["plant-akron", "Akron Assembly"], DA: [string, string] = ["plant-dayton", "Dayton Extrusion"], TO: [string, string] = ["plant-toledo", "Toledo Moulding"];

const SEEDS: Seed[] = [
  { plant: AK, id: "line-a1", name: "Filler line 1", oee: 0.812, step: 0.004, loss: ["Equipment failure", 420], critical: 2 },
  { plant: AK, id: "line-a2", name: "Packaging line 2", oee: 0.768, step: 0.002, loss: ["Minor stops", 210] },
  { plant: DA, id: "line-d1", name: "Extruder 1", oee: 0.72, step: -0.003, loss: ["Setup and adjustment", 305], critical: 1 },
  { plant: DA, id: "line-d2", name: "Extruder 2", oee: 0.69, step: 0.001, loss: ["Equipment failure", 190],
    marks: [{ kind: "definition", reason: `Different KPI definition (kpi-library-91be70d2, the library is on ${DEFINITION})` }],
    definition: "kpi-library-91be70d2" },
  { plant: TO, id: "line-t1", name: "Blow moulder", oee: 0.64, step: 0.001, loss: ["Reduced speed", 260], critical: 3, fresh: "stale",
    marks: [{ kind: "stale", reason: "Stale data: the last reading was 6 days ago" }] },
  { plant: TO, id: "line-t2", name: "Capper", oee: 0.7, step: 0, loss: ["Minor stops", 80],
    marks: [{ kind: "untrusted", reason: "Data not yet trusted: No data on 2 weekdays: 2026-12-09, 2026-12-10" }] },
];

function rank(rows: { id: string; v: number | null }[]): Map<string, number> {
  const out = new Map<string, number>();
  const got = rows.filter((r) => r.v != null).sort((a, b) => (b.v as number) - (a.v as number));
  got.forEach((r, i) => out.set(r.id, i && got[i - 1].v === r.v ? (out.get(got[i - 1].id) as number) : i + 1));
  return out;
}

export function samplePortfolio(weeks: 4 | 13 = 13): Portfolio {
  const lines = SEEDS.map((s) => line(s, weeks));
  const ranks = rank(lines.filter((l) => l.comparable).map((l) => ({ id: l.line_id, v: l.oee })));
  for (const l of lines) l.rank = ranks.get(l.line_id) ?? null;
  const plants: PortfolioPlant[] = [AK, DA, TO].map(([id, name]) => {
    const mine = lines.filter((l) => l.plant_id === id), ok = mine.filter((l) => l.comparable);
    const t = Array.from({ length: weeks }, (_, i) => (ok.length ? Math.round((ok.reduce((a, l) => a + (l.trend[i] as number), 0) / ok.length) * 1000) / 1000 : null));
    const losses = new Map<string, number>();
    for (const l of ok) if (l.top_loss) losses.set(l.top_loss.label, (losses.get(l.top_loss.label) ?? 0) + l.top_loss.minutes);
    const top = [...losses].sort((a, b) => b[1] - a[1])[0];
    const marks: Mark[] = !ok.length ? [{ kind: "no_comparable", reason: "No line of this plant can be compared yet" }]
      : ok.length < mine.length ? [{ kind: "partial", reason: `${mine.length - ok.length} of ${mine.length} lines left out of the plant figure` }] : [];
    const stale = mine.every((l) => l.freshness === "stale");
    return { plant_id: id, plant_name: name, lines: mine.length, ranked_lines: ok.length, rank: null, marks, oee: t[t.length - 1], trend: t,
      change_points: change(t), top_loss: top ? { label: top[0], minutes: top[1] } : null, critical_open: mine.reduce((a, l) => a + l.critical_open, 0),
      freshness: stale ? "stale" : "fresh", last_data_at: stale ? STALE : FRESH };
  });
  const plantRanks = rank(plants.map((p) => ({ id: p.plant_id, v: p.oee })));
  for (const p of plants) p.rank = plantRanks.get(p.plant_id) ?? null;
  lines.sort((a, b) => a.plant_name.localeCompare(b.plant_name) || (a.rank ?? 99) - (b.rank ?? 99) || a.line_name.localeCompare(b.line_name));
  return { weeks, week: "2026-W50", definition_id: DEFINITION, scope: "company", plant_id: null, sample: true, plants, lines, truncated: false };
}
