"use client";
/** Shift by hour: one row per shift (or day), one cell per hour. One hue, darker means more. When more of the thing
 *  is worse (stopped minutes) the hue is the warning colour; the number is in the tooltip and the table. */
import { useState } from "react";
import { SERIES_COLORS, TOKEN } from "@/features/chart-theme";
import { formatMetric } from "@/features/metric-source/format";
import { ChartFrame, Tip, type ChartEmpty } from "./frame";
import { pointText, type ChartPoint } from "./spec";

export interface HeatRow { key: string; label: string; cells: ChartPoint[] }

export function HeatStrip({ title, caption, rows, unit = "min", worse = "high", loading, empty, className, testId }: {
  title: string; caption?: string; rows: HeatRow[]; unit?: string; worse?: "high" | "none"; loading?: boolean; empty?: ChartEmpty; className?: string; testId?: string;
}) {
  const max = Math.max(0, ...rows.flatMap((r) => r.cells.map((c) => c.value ?? 0)));
  const cols = Math.max(0, ...rows.map((r) => r.cells.length));
  const [tip, setTip] = useState<{ r: number; c: number } | null>(null);
  const table = {
    columns: ["Row", ...Array.from({ length: cols }, (_, i) => rows[0]?.cells[i]?.label ?? String(i))],
    rows: rows.map((r) => [r.label, ...r.cells.map((c) => formatMetric(c.value, unit))]),
  };
  const hue = worse === "high" ? TOKEN.warn.css : SERIES_COLORS[0];
  const tipCell = tip ? rows[tip.r]?.cells[tip.c] : null;
  return (
    <ChartFrame title={title} caption={caption} shape="strip" loading={loading} empty={empty} isEmpty={max === 0} table={table} className={className} testId={testId}>
      {() => (
        <div className="relative" onMouseLeave={() => setTip(null)}>
          <div role="table" aria-label={title} className="space-y-0.5">
            {rows.map((r, ri) => (
              <div key={r.key} role="row" className="grid items-center gap-0.5" style={{ gridTemplateColumns: `4.5rem repeat(${cols}, minmax(0, 1fr))` }}>
                <span role="rowheader" className="truncate text-[10px] text-ink-muted">{r.label}</span>
                {r.cells.map((c, ci) => (
                  <button key={c.key} type="button" role="cell" data-heat={c.value ?? ""} aria-label={pointText(c, unit)}
                    onMouseEnter={() => setTip({ r: ri, c: ci })} onFocus={() => setTip({ r: ri, c: ci })} onBlur={() => setTip(null)}
                    className="h-5 rounded-[2px] focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent"
                    style={{ background: c.value == null ? "var(--color-surface-sunken)" : `color-mix(in srgb, ${hue} ${Math.round(Math.max(0, c.value) / (max || 1) * 90) + 6}%, ${TOKEN.surface.css})` }} />
                ))}
              </div>
            ))}
            <div className="grid gap-0.5 text-[10px] text-ink-faint" style={{ gridTemplateColumns: `4.5rem repeat(${cols}, minmax(0, 1fr))` }} aria-hidden>
              <span />{Array.from({ length: cols }, (_, i) => <span key={i} className="text-center">{i % 3 === 0 ? rows[0]?.cells[i]?.label ?? i : ""}</span>)}
            </div>
          </div>
          {tipCell && tip && <Tip at={{ x: 72 + ((tip.c + 0.5) / Math.max(cols, 1)) * 568, y: 22 * (tip.r + 1), w: 640, h: 22 * (rows.length + 2) }}>{pointText(tipCell, unit)}</Tip>}
        </div>
      )}
    </ChartFrame>
  );
}
