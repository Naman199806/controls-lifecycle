"use client";
/** Plant roll-up: only a sum of the lines. Each line contributes its approved scenario (else its newest draft);
 *  planning happens on the line pages. Risk over the years, spend by year, the lines and the top packages. */
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, EmptyState, Stat, Table, Td, Th } from "@/components/ui/primitives";
import { ROADMAP_USES_API, downloadPlant } from "./api";
import { RiskChart, SpendChart } from "./charts";
import { formatRange, lineRoadmapHref } from "./logic";
import { StatusBadge } from "./scenario-panel";
import type { PlantRoadmap } from "./types";

function Exports({ plantId }: { plantId: string }) {
  const [busy, setBusy] = useState<"pdf" | "xlsx" | null>(null);
  const [error, setError] = useState<unknown>(null);
  async function run(f: "pdf" | "xlsx") {
    setBusy(f); setError(null);
    try { await downloadPlant(plantId, f); } catch (e) { setError(e); } finally { setBusy(null); }
  }
  return (
    <div className="flex flex-col items-stretch gap-2 sm:items-end">
      <div className="flex flex-wrap gap-2" role="group" aria-label="Plant board pack">
        <Button className="h-10" disabled={busy != null} onClick={() => void run("pdf")}>{busy === "pdf" ? "Preparing PDF…" : "Download one-page PDF"}</Button>
        <Button className="h-10" disabled={busy != null} onClick={() => void run("xlsx")}>{busy === "xlsx" ? "Preparing Excel…" : "Download Excel"}</Button>
      </div>
      {!ROADMAP_USES_API && <p className="text-xs text-ink-faint">Sample data: files are made by the API.</p>}
      {error != null && <ErrorNotice error={error} />}
    </div>
  );
}

export { Exports as PlantRoadmapExports };

export function PlantRollupView({ data }: { data: PlantRoadmap }) {
  const r = data.rollup;
  const planned = data.lines.filter((l) => l.scenario_id);
  if (data.lines.length === 0) {
    return <EmptyState title="No lines in this plant yet" body="Add a line and its machines; each line plans its own roadmap." />;
  }
  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-4 xl:grid-cols-4">
        <Stat label="Plant risk now → end" tone="accent" value={`${r.risk_now} → ${r.risk_end}`} hint="Sum of the lines' risk points" />
        <Stat label="Total spend (est.)" value={formatRange(r.total_spend)} hint="Sum of the lines' chosen scenarios" />
        <Stat label="Lines with a plan" value={`${planned.length} of ${data.lines.length}`} hint={`${data.lines.filter((l) => l.status === "approved").length} approved`} />
        <Stat label="Years" value={r.years.length ? `${r.years[0].year}–${r.years[r.years.length - 1].year}` : "—"} hint="Earliest to latest line plan" />
      </div>
      {r.years.length > 0 && (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card><CardHeader title="Risk over the years" subtitle="Plant risk points at each year end" />
            <div className="px-4 py-3"><RiskChart title="Plant risk points" points={[{ label: "Now", risk: r.risk_now }, ...r.years.map((y) => ({ label: String(y.year), risk: y.risk_end }))]} /></div></Card>
          <Card><CardHeader title="Spend by year" subtitle="High end, all lines" />
            <div className="px-4 py-3"><SpendChart title="Plant spend per year" years={r.years.map((y) => ({ year: y.year, spend: y.spend.high ?? 0, budget: null }))} /></div></Card>
        </div>
      )}
      <section aria-labelledby="lines-h" className="space-y-2">
        <h2 id="lines-h" className="text-sm font-semibold text-ink">Lines</h2>
        <Table>
          <thead><tr><Th>Line</Th><Th>Scenario</Th><Th className="text-right">Risk now → end</Th><Th className="text-right">Spend (est.)</Th><Th /></tr></thead>
          <tbody>
            {data.lines.map((l) => {
              const roll = r.lines.find((x) => x.line_id === l.line_id);
              return (
                <tr key={l.line_id}>
                  <Td className="font-medium">{l.line_name}</Td>
                  <Td>{l.scenario_name ? <span className="inline-flex flex-wrap items-center gap-2">{l.scenario_name}{l.status && <StatusBadge status={l.status} />}</span> : <span className="text-ink-faint">No scenario yet</span>}</Td>
                  <Td className="text-right tabular-nums">{roll ? `${roll.risk_now} → ${roll.risk_end}` : "—"}</Td>
                  <Td className="text-right tabular-nums">{roll ? formatRange(roll.total_spend) : "—"}</Td>
                  <Td className="text-right"><Link className="inline-flex min-h-10 items-center text-sm font-medium text-ink underline-offset-2 hover:underline" href={lineRoadmapHref(l.line_id)}>{l.scenario_id ? "Open roadmap" : "Plan this line"}</Link></Td>
                </tr>
              );
            })}
          </tbody>
        </Table>
      </section>
      {r.top_packages.length > 0 && (
        <section aria-labelledby="top-h" className="space-y-2">
          <h2 id="top-h" className="text-sm font-semibold text-ink">Top packages by risk removed</h2>
          <ul className="divide-y divide-line rounded-lg border border-line bg-surface">
            {r.top_packages.map((t) => (
              <li key={`${t.line_id}-${t.key}`} className="flex flex-col gap-1 px-4 py-2 text-sm sm:flex-row sm:items-center sm:justify-between">
                <span className="min-w-0"><Link className="font-medium text-ink underline-offset-2 hover:underline" href={`${lineRoadmapHref(t.line_id)}#${t.key}`}>{t.label}</Link>
                  <span className="block text-xs text-ink-muted">{t.line_name} · {t.year}</span></span>
                <span className="shrink-0 text-xs tabular-nums text-ink-muted">{formatRange(t.cost)} · {t.risk_reduction} points removed{t.cost.high ? ` · ${((t.risk_reduction / t.cost.high) * 1000).toFixed(1)} per 1,000` : ""}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
      <p className="text-xs text-ink-faint">{data.source} Calculator {data.calculator_version}.</p>
    </div>
  );
}
