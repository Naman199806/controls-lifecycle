/** Spare-parts coverage for one machine: how many of its devices have an exact spare on the shelf. */
export interface CoverageSummary {
  total: number;
  exact: number;
  series_mismatch: number;
  no_spare: number;
  /** Share of devices with an exact spare, 0-100, rounded. */
  coveredPct: number;
}

export function summarizeCoverage(matches: { match_type: string }[]): CoverageSummary {
  const s: CoverageSummary = { total: matches.length, exact: 0, series_mismatch: 0, no_spare: 0, coveredPct: 0 };
  for (const m of matches) {
    if (m.match_type === "exact") s.exact++;
    else if (m.match_type === "series_mismatch") s.series_mismatch++;
    else s.no_spare++;
  }
  s.coveredPct = s.total ? Math.round((s.exact / s.total) * 100) : 0;
  return s;
}
