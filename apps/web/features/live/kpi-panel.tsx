"use client";
/** Live OEE for the running shift, per line and machine, with the act-now card (brief 284). Same numbers and the same
 *  click-to-explain (262) as the daily page: availability, performance and quality come from rules.kpi through
 *  rules.live_kpi. Read-only. `compact` is the floor / phone strip: the same payload, fewer words. */
import { useEffect, useState } from "react";
import { MetricValue } from "@/components/metric/metric-value";
import { Badge, Button, Card, Field, Input } from "@/components/ui/primitives";
import { usePoll } from "./use-poll";
import { ActNowCard } from "./act-now-card";
import { getLiveKpis, saveThresholds } from "./kpi-api";
import { KPI_REFRESH_MS, freshnessText, isOld, toPercent, reconcileText, validateThresholds } from "./kpi-logic";
import type { LiveKpis, OeeBlock, Thresholds } from "./kpi-types";

function useNow(): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, []);
  return now;
}

function Oee({ b, owner, period, compact }: { b: OeeBlock; owner: { id: string; name: string }; period: string; compact: boolean }) {
  const items: [string, string, number | null][] = [["OEE", "oee", b.oee], ["Availability", "availability", b.availability], ["Performance", "performance", b.performance], ["Quality", "quality", b.quality]];
  return (
    <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
      {items.map(([label, kpi, v]) => (
        <div key={kpi}><dt className="text-xs text-ink-muted">{label}</dt>
          <dd className="text-xl font-semibold tabular-nums text-ink" data-testid={`live-${kpi}`}><MetricValue kpi={kpi} value={toPercent(v)} owner={owner} period={period} className={compact ? "inline-flex min-h-12 items-center" : undefined} /></dd></div>
      ))}
    </dl>
  );
}

function Thresholds({ lineId, t, onSaved }: { lineId: string; t: Thresholds; onSaved: () => void }) {
  const [v, setV] = useState(t);
  const [msg, setMsg] = useState<string | null>(null);
  const num = (k: keyof Thresholds) => (e: React.ChangeEvent<HTMLInputElement>) => setV({ ...v, [k]: Number(e.target.value) });
  const save = async () => {
    const err = validateThresholds(v);
    if (err) { setMsg(err); return; }
    try { await saveThresholds(lineId, v); setMsg("Saved."); onSaved(); } catch { setMsg("Could not save. Try again."); }
  };
  return (
    <details className="text-sm" data-testid="thresholds">
      <summary className="cursor-pointer text-ink-muted">Act-now limits for this line</summary>
      <div className="mt-2 grid gap-3 sm:grid-cols-3">
        <Field label="Stopped longer than (min), when a fault has no history"><Input type="number" value={v.default_stop_minutes} onChange={num("default_stop_minutes")} aria-label="Stopped longer than minutes" /></Field>
        <Field label="Behind plan by more than (%)"><Input type="number" value={v.behind_plan_pct} onChange={num("behind_plan_pct")} aria-label="Behind plan percent" /></Field>
        <Field label="Past fixes needed for a usual fix time"><Input type="number" value={v.min_history} onChange={num("min_history")} aria-label="Past fixes needed" /></Field>
      </div>
      <div className="mt-2 flex items-center gap-3"><Button onClick={save}>Save limits</Button>{msg && <span role="status" className="text-xs text-ink-muted">{msg}</span>}</div>
    </details>
  );
}

export function LiveKpiPanel({ lineId, lineName, compact = false }: { lineId: string; lineName: string; compact?: boolean }) {
  const now = useNow();
  const live = usePoll(() => getLiveKpis(lineId, lineName), KPI_REFRESH_MS, [lineId, lineName]);
  const k: LiveKpis | null = live.data;
  if (!k) return <Card className="px-4 py-3 text-sm text-ink-muted" data-testid="live-kpis-loading">{live.error ? "Live numbers are not available right now." : "Loading live numbers"}</Card>;
  const old = isOld(k, now);
  const owner = { id: k.line.id, name: k.line.name };
  const period = k.closed ? "this shift (closed)" : "this shift so far";
  return (
    <div className="space-y-3" data-testid="live-kpis" data-closed={k.closed || undefined}>
      {k.act_now && <ActNowCard card={k.act_now} />}
      <Card className="px-4 py-3">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-ink">{k.line.name} OEE, {period}</h2>
          <span data-testid="live-freshness" aria-live="polite">{old ? <Badge tone="danger">{freshnessText(k, now)}</Badge> : <span className="text-xs text-ink-muted">{freshnessText(k, now)}</span>}</span>
        </div>
        <Oee b={k.oee} owner={owner} period={period} compact={compact} />
        {k.oee.warnings.map((w) => <p key={w} className="mt-2 text-xs text-ink-muted">{w}</p>)}
        {!compact && (
          <ul className="mt-3 divide-y divide-line border-t border-line" aria-label="OEE by machine">
            {k.machines.map((m) => (
              <li key={m.id} className="flex items-center justify-between gap-3 py-1.5 text-sm" data-testid={`live-machine-${m.id}`}>
                <span className="text-ink">{m.name} <span className="text-xs text-ink-muted">{m.state}</span></span>
                <span className="tabular-nums text-ink"><MetricValue kpi="oee" value={toPercent(m.oee.oee)} owner={{ id: m.id, name: m.name }} period={period} /></span>
              </li>
            ))}
          </ul>
        )}
        {!compact && <p className="mt-3 text-xs text-ink-muted" data-testid="live-reconcile">{reconcileText(k.reconciliation)}</p>}
      </Card>
      {!compact && <Thresholds key={JSON.stringify(k.thresholds)} lineId={k.line.id} t={k.thresholds} onSaved={() => undefined} />}
    </div>
  );
}
