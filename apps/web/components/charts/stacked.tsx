"use client";
/** Rows of stacked segments (parts of a whole, e.g. run / stopped / starved). From zero, at most five segments,
 *  the segment name written inside when it fits and always in the table. */
import { SERIES_COLORS, SERIES_DASH, MAX_SERIES, TOKEN } from "@/features/chart-theme";
import { formatMetric } from "@/features/metric-source/format";
import { ChartFrame, type ChartEmpty } from "./frame";

export interface StackedRow { key: string; label: string; parts: { key: string; label: string; value: number }[]; href?: string }

export function Stacked({ title, caption, rows, unit = "min", loading, empty, className, testId }: {
  title: string; caption?: string; rows: StackedRow[]; unit?: string; loading?: boolean; empty?: ChartEmpty; className?: string; testId?: string;
}) {
  const keys = Array.from(new Set(rows.flatMap((r) => r.parts.map((p) => p.key)))).slice(0, MAX_SERIES);
  const name = (k: string) => rows.flatMap((r) => r.parts).find((p) => p.key === k)?.label ?? k;
  const max = Math.max(0, ...rows.map((r) => r.parts.filter((p) => keys.includes(p.key)).reduce((s, p) => s + Math.max(0, p.value), 0)));
  const table = {
    columns: ["Item", ...keys.map(name), "Total"],
    rows: rows.map((r) => [r.label, ...keys.map((k) => formatMetric(r.parts.find((p) => p.key === k)?.value ?? null, unit)),
      formatMetric(r.parts.filter((p) => keys.includes(p.key)).reduce((s, p) => s + p.value, 0), unit)]),
  };
  return (
    <ChartFrame title={title} caption={caption} shape="stacked" loading={loading} empty={empty} isEmpty={max === 0} table={table} className={className} testId={testId}>
      {() => (
        <div className="space-y-2">
          {rows.map((r) => {
            const total = r.parts.filter((p) => keys.includes(p.key)).reduce((s, p) => s + Math.max(0, p.value), 0);
            return (
              <div key={r.key} data-stacked={r.key}>
                <div className="flex justify-between text-xs text-ink-muted"><span className="text-ink">{r.label}</span><span className="tabular-nums">{formatMetric(total, unit)}</span></div>
                <div className="flex h-5 overflow-hidden rounded-sm" style={{ background: "var(--color-surface-sunken)" }} role="img"
                  aria-label={`${r.label}: ${keys.map((k) => `${name(k)} ${formatMetric(r.parts.find((p) => p.key === k)?.value ?? 0, unit)}`).join(", ")}`}>
                  {keys.map((k, i) => {
                    const v = Math.max(0, r.parts.find((p) => p.key === k)?.value ?? 0);
                    const w = max ? (v / max) * 100 : 0;
                    return (
                      <div key={k} style={{ width: `${w}%`, background: SERIES_COLORS[i], borderRight: w > 0 ? `1px solid ${TOKEN.surface.css}` : undefined }}
                        title={`${name(k)}: ${formatMetric(v, unit)}`} className="flex items-center overflow-hidden">
                        {w >= 18 && <span className="truncate px-1 text-[10px] font-medium" style={{ color: i === 1 || i === 4 ? TOKEN.ink.css : TOKEN.surface.css }}>{name(k)}</span>}
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })}
          <p className="flex flex-wrap gap-x-3 text-[10px] text-ink-muted" aria-hidden>
            {keys.map((k, i) => <span key={k} className="inline-flex items-center gap-1"><span className="inline-block h-2 w-2 rounded-sm" style={{ background: SERIES_COLORS[i] }} data-dash={SERIES_DASH[i] ?? ""} />{name(k)}</span>)}
          </p>
        </div>
      )}
    </ChartFrame>
  );
}
