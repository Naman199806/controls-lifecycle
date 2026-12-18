"use client";
/** The body of "explain this number" (brief 262): formula and its cited definition, inputs, data source and freshness,
 *  8-week trend, what moved it, and any other value the same number has shown elsewhere. Rules only: the text is the
 *  same every time for the same data. Copy as text writes it for an email. */
import { useState } from "react";
import { Sparkline } from "@/components/charts/sparkline";
import { Button } from "@/components/ui/primitives";
import { definitionOf } from "./definitions";
import { disagreements, explanationText, type Explanation, type Reading } from "./explain";
import { formatMetric } from "./format";
import { statusLabel, type MetricOwner, type MetricStatus } from "./reading";
import { readingsFor } from "./readings";
import { useExplanation } from "./use-explanation";

export interface PanelProps {
  kpi: string; value: number | null | undefined; owner?: MetricOwner; period?: string; scope?: string; unit?: string;
  status: MetricStatus; coverage?: number | null; hint?: string;
}

const H = "text-xs font-semibold text-ink-muted";

export function ExplainPanel(p: PanelProps) {
  const d = definitionOf(p.kpi);
  const unit = p.unit ?? d.unit;
  const loaded = useExplanation(p.kpi, p.owner);
  const [copied, setCopied] = useState(false);
  const here: Reading | null = p.owner && p.value != null ? { kpi: p.kpi, ownerId: p.owner.id, value: p.value, period: p.period ?? "this period", scope: p.scope } : null;
  const other = here ? disagreements(here, readingsFor(p.kpi, here.ownerId)) : [];
  const status = [statusLabel(p.status, p.coverage), loaded.trust, loaded.freshness, p.hint].filter(Boolean).join(". ");
  const ex: Explanation = { kpi: p.kpi, value: p.value, owner: p.owner?.name, period: p.period, unit: p.unit, status, inputs: loaded.inputs,
    contributions: loaded.contributions, trend: loaded.trend, freshness: undefined, disagreements: other };
  async function copy() {
    try { await navigator.clipboard.writeText(explanationText(ex)); setCopied(true); } catch { /* clipboard unavailable */ }
  }
  const c = loaded.contributions;
  return (
    <div className="space-y-3 text-sm" data-explain-number={p.kpi}>
      <div>
        <p className="font-semibold text-ink">{d.name}{p.owner ? ` · ${p.owner.name}` : ""}</p>
        <p className="text-lg font-semibold text-ink" data-explain-value="">{formatMetric(p.value, unit)}{p.period && <span className="ml-2 text-xs font-normal text-ink-muted">{p.period}</span>}</p>
      </div>
      <section aria-label="Formula" className="space-y-1">
        <h3 className={H}>Formula</h3>
        <p className="text-ink" data-explain-formula="">{d.formula}</p>
        <p className="font-mono text-xs text-ink-faint" data-explain-source="">Definition: {d.source}</p>
      </section>
      {loaded.inputs.length > 0 && (
        <section aria-label="Inputs" className="space-y-1" data-explain-inputs="">
          <h3 className={H}>Inputs this period</h3>
          <dl className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-0.5 text-xs">
            {loaded.inputs.map((i) => (<div key={i.label} className="contents"><dt className="text-ink-muted">{i.label}</dt><dd className="text-right font-medium tabular-nums text-ink">{i.value}</dd></div>))}
          </dl>
        </section>
      )}
      <section aria-label="Data" className="space-y-1" data-explain-data="">
        <h3 className={H}>Data</h3>
        <p className="text-xs text-ink">{status}</p>
        <p className="text-xs text-ink-muted">Source: {d.source}</p>
      </section>
      {loaded.ready && (
        <section aria-label="Trend" className="space-y-1" data-explain-trend="">
          <h3 className={H}>Last 8 weeks</h3>
          {loaded.trend.filter((v) => v != null).length > 1
            ? <Sparkline kpi={p.kpi} values={loaded.trend} unit={p.unit} className="h-10 w-full" />
            : <p className="text-xs text-ink-muted">No weekly values for this number yet.</p>}
        </section>
      )}
      {c && (
        <section aria-label="What moved it" className="space-y-1" data-explain-moved="">
          <h3 className={H}>What moved it</h3>
          <ol className="space-y-0.5 text-xs">
            {c.top.map((x) => (<li key={x.label} className="flex justify-between gap-3"><span className="min-w-0 truncate text-ink" title={x.label}>{x.label}</span><span className="shrink-0 tabular-nums text-ink-muted">{formatMetric(x.minutes, "min")} · {x.sharePct}%</span></li>))}
          </ol>
          <p className="text-xs text-ink-faint">Top 3 of {formatMetric(c.totalMinutes, "min")} ({loaded.contributionsBy}). Added up from the stop log; nothing estimated.</p>
        </section>
      )}
      {other.length > 0 && (
        <section aria-label="Other values" className="space-y-1 rounded-md border border-line bg-surface-sunken p-2" data-explain-disagree="">
          <h3 className={H}>Shown differently elsewhere</h3>
          <ul className="space-y-1 text-xs">
            {other.map((o) => (<li key={`${o.other.period}|${o.other.scope}|${o.other.value}`}><span className="font-medium text-ink">{formatMetric(o.other.value, unit)}</span> <span className="text-ink-muted">({o.other.period}{o.other.scope ? `, ${o.other.scope}` : ""}). {o.why}</span></li>))}
          </ul>
        </section>
      )}
      <div className="flex items-center gap-2 border-t border-line pt-2">
        <Button size="sm" onClick={copy} data-explain-copy="">{copied ? "Copied" : "Copy as text"}</Button>
        <span role="status" className="sr-only">{copied ? "Explanation copied" : ""}</span>
      </div>
    </div>
  );
}
