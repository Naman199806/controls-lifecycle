"use client";
/** Dashboard tiles: "OEE this week" across lines with counts, and the single biggest loss.
 *  Loaded on their own so a missing KPI service never blocks the rest of the overview. */
import Link from "next/link";
import { Explain } from "@/components/ui/explain";
import { Card } from "@/components/ui/primitives";
import { getKpiSummary } from "@/features/kpis/api";
import { MetricValue } from "@/components/metric/metric-value";
import { fromRatio, minutesText } from "@/features/metric-source/format";
import { changeText } from "@/features/kpis/logic";
import { proposalsHref } from "@/features/parts/links";
import { useLoad } from "@/features/plants/use-load";

export function KpiTiles({ tenantKey }: { tenantKey: string | null }) {
  const { data, error } = useLoad(() => getKpiSummary(7), [tenantKey]);
  if (error != null || !data || !data.has_data) return null;   // no MES imports yet: no tiles
  const line = data.lines.length === 1 ? data.lines[0] : null;
  const loss = data.top_loss;
  const owner = line ? { id: line.id, name: line.name } : { id: "all-lines", name: "All lines" };
  return (
    <div data-tour="kpi-tiles" className="grid gap-4 md:grid-cols-2">
      <Card className="px-4 py-3">
        <div className="text-xs font-medium text-ink-muted"><Explain term="oee" /> · last 7 days</div>
        <div className="mt-1 flex items-baseline gap-3">
          <span className={`text-2xl font-semibold tabular-nums ${data.change.direction === "down" ? "text-danger" : "text-ink"}`}><MetricValue kpi="oee" value={fromRatio(data.current.oee)} owner={owner} period="last 7 days" /></span>
          <span className="text-xs text-ink-faint">{changeText(data.change)}</span>
        </div>
        <div className="mt-0.5 text-xs text-ink-faint">
          {line ? <Link href={line.href} className="hover:text-ink hover:underline">{line.name}</Link>
            : `${data.lines.length} lines with production counts`}
          {" · "}<Explain term="availability" /> <MetricValue kpi="availability" value={fromRatio(data.current.availability)} owner={owner} period="last 7 days" /> · <Explain term="performance" /> <MetricValue kpi="performance" value={fromRatio(data.current.performance)} owner={owner} period="last 7 days" /> · <Explain term="quality" /> <MetricValue kpi="quality" value={fromRatio(data.current.quality)} owner={owner} period="last 7 days" />
        </div>
      </Card>
      <Card className="px-4 py-3">
        <div className="text-xs font-medium text-ink-muted">Top loss this week</div>
        {loss ? (
          <>
            <div className="mt-1 flex items-baseline gap-3">
              <span className="text-2xl font-semibold tabular-nums text-ink">{minutesText(loss.minutes)}</span>
              <span className="truncate text-sm text-ink">{[loss.reason_code, loss.reason_text].filter(Boolean).join(" · ") || "No reason given"}</span>
            </div>
            <div className="mt-0.5 truncate text-xs text-ink-faint">
              {loss.machine_href ? <Link href={loss.machine_href} className="hover:text-ink hover:underline">{loss.machine_name}</Link> : "Line (no machine matched)"}
              {loss.line_id && <> · <Link href={`/lines/${encodeURIComponent(loss.line_id)}/kpis`} className="hover:text-ink hover:underline">{loss.line_name ?? "Line"} KPIs</Link></>}
              {` · ${loss.events} stop${loss.events === 1 ? "" : "s"}`}
            </div>
            {loss.line_id && (
              <Link href={proposalsHref(loss.line_id, loss.reason_code)} className="mt-1 inline-block text-xs font-medium text-ink underline underline-offset-2">
                Improvements for this loss
              </Link>
            )}
          </>
        ) : <div className="mt-1 text-sm text-ink-muted">No unplanned stops this week.</div>}
      </Card>
    </div>
  );
}
