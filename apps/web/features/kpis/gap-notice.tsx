/** "Not read" notice (brief 336) for the line's page and the KPI view: the stretches left out of the numbers. */
import { gapLines, type KpiGap } from "./gaps";

export function GapNotice({ gaps }: { gaps: KpiGap[] }) {
  if (!gaps.length) return null;
  const lines = gapLines(gaps);
  return (
    <section className="rounded-lg border border-line bg-surface px-4 py-3 shadow-card" data-link-gaps aria-label="Stretches that were not read">
      <h2 className="text-sm font-medium text-ink">{gaps.length === 1 ? "A stretch was not read" : `${gaps.length} stretches were not read`}</h2>
      <p className="text-sm text-ink-muted">Counted neither as running nor as stopped. Nothing is filled in.</p>
      <ul className="mt-1 list-disc pl-4 text-sm tabular-nums text-ink">
        {lines.slice(-5).map((l, i) => <li key={`${i}-${l}`}>{l}</li>)}
      </ul>
      {lines.length > 5 && <p className="text-xs text-ink-muted">The latest 5 of {lines.length} are listed.</p>}
    </section>
  );
}
