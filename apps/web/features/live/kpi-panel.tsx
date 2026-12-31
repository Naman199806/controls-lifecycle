"use client";
/** Live OEE for the running shift, per line and machine, with the act-now card (brief 284). Same numbers and the same
 *  click-to-explain (262) as the daily page: availability, performance and quality come from rules.kpi through
 *  rules.live_kpi. Read-only. `compact` is the floor / phone strip: the same payload, fewer words. */
import { useEffect, useState } from "react";
import { MetricValue } from "@/components/metric/metric-value";
import { Badge, Button, Card, Field, Input } from "@/components/ui/primitives";
import { useT } from "@/lib/i18n/use-locale";
import { usePoll } from "./use-poll";
import { ActNowCard } from "./act-now-card";
import { getLiveKpis, saveThresholds } from "./kpi-api";
import { KPI_REFRESH_MS, freshnessText, isOld, toPercent, reconcileText, validateThresholds } from "./kpi-logic";
import type { LiveKpis, OeeBlock, Thresholds } from "./kpi-types";
import { MayRead, NotForYou } from "@/features/access/may-read";

function useNow(): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, []);
  return now;
}

function Oee({ b, owner, period, compact }: { b: OeeBlock; owner: { id: string; name: string }; period: string; compact: boolean }) {
  const { t } = useT();
  // The KPI id is what carries the cited definition: only the label is translated.
  const items: [string, number | null][] = [["oee", b.oee], ["availability", b.availability], ["performance", b.performance], ["quality", b.quality]];
  return (
    <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
      {items.map(([kpi, v]) => (
        <div key={kpi}><dt className="text-xs text-ink-muted">{t(`live.${kpi}`)}</dt>
          <dd className="text-xl font-semibold tabular-nums text-ink" data-testid={`live-${kpi}`}><MetricValue kpi={kpi} value={toPercent(v)} owner={owner} period={period} className={compact ? "inline-flex min-h-12 items-center" : undefined} /></dd></div>
      ))}
    </dl>
  );
}

function Thresholds({ lineId, limits, onSaved }: { lineId: string; limits: Thresholds; onSaved: () => void }) {
  const { t } = useT();
  const [v, setV] = useState(limits);
  const [msg, setMsg] = useState<string | null>(null);
  const num = (k: keyof Thresholds) => (e: React.ChangeEvent<HTMLInputElement>) => setV({ ...v, [k]: Number(e.target.value) });
  const save = async () => {
    const err = validateThresholds(v, t);
    if (err) { setMsg(err); return; }
    try { await saveThresholds(lineId, v); setMsg(t("live.saved")); onSaved(); } catch { setMsg(t("live.save_failed")); }
  };
  return (
    <details className="text-sm" data-testid="thresholds">
      <summary className="cursor-pointer text-ink-muted">{t("live.limits")}</summary>
      <div className="mt-2 grid gap-3 sm:grid-cols-3">
        <Field label={t("live.stopped_longer")}><Input type="number" value={v.default_stop_minutes} onChange={num("default_stop_minutes")} aria-label={t("live.stopped_aria")} /></Field>
        <Field label={t("live.behind")}><Input type="number" value={v.behind_plan_pct} onChange={num("behind_plan_pct")} aria-label={t("live.behind_aria")} /></Field>
        <Field label={t("live.history")}><Input type="number" value={v.min_history} onChange={num("min_history")} aria-label={t("live.history_aria")} /></Field>
      </div>
      <div className="mt-2 flex items-center gap-3"><Button onClick={save}>{t("live.save_limits")}</Button>{msg && <span role="status" className="text-xs text-ink-muted">{msg}</span>}</div>
    </details>
  );
}

type PanelProps = { lineId: string; lineName: string; compact?: boolean };

export function LiveKpiPanel(props: PanelProps) {
  return <MayRead read="/lines/{line_id}/live-kpis" otherwise={<NotForYou why="off" />}><Panel {...props} /></MayRead>;
}

function Panel({ lineId, lineName, compact = false }: PanelProps) {
  const { t } = useT();
  const now = useNow();
  const live = usePoll(() => getLiveKpis(lineId, lineName), KPI_REFRESH_MS, [lineId, lineName]);
  const k: LiveKpis | null = live.data;
  if (!k) return <Card className="px-4 py-3 text-sm text-ink-muted" data-testid="live-kpis-loading">{t(live.error ? "live.unavailable" : "live.loading")}</Card>;
  const old = isOld(k, now);
  const owner = { id: k.line.id, name: k.line.name };
  const period = t(k.closed ? "live.closed_period" : "live.so_far");
  return (
    <div className="space-y-3" data-testid="live-kpis" data-closed={k.closed || undefined}>
      {k.act_now && <ActNowCard card={k.act_now} />}
      <Card className="px-4 py-3">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-ink">{t("live.heading", { line: k.line.name, period })}</h2>
          <span data-testid="live-freshness" aria-live="polite">{old ? <Badge tone="danger">{freshnessText(k, now, t)}</Badge> : <span className="text-xs text-ink-muted">{freshnessText(k, now, t)}</span>}</span>
        </div>
        <Oee b={k.oee} owner={owner} period={period} compact={compact} />
        {k.oee.warnings.map((w) => <p key={w} className="mt-2 text-xs text-ink-muted">{w}</p>)}
        {!compact && (
          <ul className="mt-3 divide-y divide-line border-t border-line" aria-label={t("live.by_machine")}>
            {k.machines.map((m) => (
              <li key={m.id} className="flex items-center justify-between gap-3 py-1.5 text-sm" data-testid={`live-machine-${m.id}`}>
                <span className="text-ink">{m.name} <span className="text-xs text-ink-muted">{m.state}</span></span>
                <span className="tabular-nums text-ink"><MetricValue kpi="oee" value={toPercent(m.oee.oee)} owner={{ id: m.id, name: m.name }} period={period} /></span>
              </li>
            ))}
          </ul>
        )}
        {!compact && <p className="mt-3 text-xs text-ink-muted" data-testid="live-reconcile">{reconcileText(k.reconciliation, t)}</p>}
      </Card>
      {!compact && <Thresholds key={JSON.stringify(k.thresholds)} lineId={k.line.id} limits={k.thresholds} onSaved={() => undefined} />}
    </div>
  );
}
