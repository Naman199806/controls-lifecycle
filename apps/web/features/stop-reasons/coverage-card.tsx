"use client";
/**
 * "% of downtime minutes with a reason", per shift (brief 211): a card on the line home and a row in the go-live
 * checklist. The number is minutes with a reason over all unplanned downtime minutes; a shift with no downtime shows a
 * dash, never 100 %. Read-only: it only counts what operators entered.
 */
import Link from "next/link";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Card, Skeleton } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { useT } from "@/lib/i18n/use-locale";
import { getCoverage, isSampleMode } from "./api";
import { coverageTone, minutesLabel, pctLabel } from "./logic";

const enc = encodeURIComponent;
const TONE = { good: "success", warn: "accent", bad: "danger", none: "neutral" } as const;

export function StopReasonCoverageCard({ lineId, area, scope }: { lineId: string; area?: string; scope?: string | null }) {
  const cov = useLoad(() => getCoverage(lineId, 7, area), [lineId, area]);
  const { t } = useT();
  if (cov.error != null) return <ErrorNotice error={cov.error} />;
  if (!cov.data) return <Skeleton className="mb-4 h-52" />;
  const c = cov.data;
  const tone = coverageTone(c.pct);
  const shown = c.shifts.filter((s) => s.downtime_minutes > 0).slice(-6);
  return (
    <Card className="mb-4 px-4 py-3" >
      <section aria-labelledby="stop-cov-h" data-testid="stop-coverage">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="stop-cov-h" className="text-sm font-semibold text-ink">Stops with a reason <span className="font-normal text-ink-muted">· last {c.days} days{scope ? ` · ${scope}` : ""}</span></h2>
          <div className="flex items-center gap-2">
            {isSampleMode() && <Badge tone="info">Sample data</Badge>}
            <Link href={`/floor/stops?l=${enc(lineId)}${area ? `&area=${enc(area)}` : ""}`} className="text-sm font-medium text-accent-strong hover:underline">Give reasons</Link>
          </div>
        </div>
        <p className="mt-1 flex flex-wrap items-baseline gap-x-3 text-ink">
          <span className="text-2xl font-semibold tabular-nums" data-testid="stop-coverage-pct">{pctLabel(c.pct)}</span>
          <Badge tone={TONE[tone]}>{tone === "none" ? "No downtime to cover" : tone === "good" ? "Good" : tone === "warn" ? "Needs attention" : "Most stops have no reason"}</Badge>
          <span className="text-sm text-ink-muted">{minutesLabel(c.with_reason_minutes)} of {minutesLabel(c.downtime_minutes)} downtime</span>
        </p>
        {shown.length > 0 && (
          <ul className="mt-2 flex flex-wrap gap-2 text-xs" aria-label={c.by_shift ? "By shift" : "By day"}>
            {shown.map((s) => <li key={s.key} className="rounded border border-line px-2 py-1 text-ink-muted"><span className="text-ink">{s.label}</span> · {pctLabel(s.pct)}</li>)}
          </ul>
        )}
        {c.line_source === "work_orders" && <p className="mt-2 text-sm text-ink" data-testid="view-empty">{t("downtime.view_empty_orders")}</p>}
        {!!c.running_minutes && <p className="mt-2 text-sm text-ink-muted">{t("downtime.view_running", { minutes: minutesLabel(c.running_minutes) })}</p>}
        <p className="mt-2 text-xs text-ink-faint">{t("downtime.view_of_log")} {c.rule}</p>
      </section>
    </Card>
  );
}
