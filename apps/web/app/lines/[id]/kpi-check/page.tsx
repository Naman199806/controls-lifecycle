"use client";
/** KPI check: does Racklore's OEE match the plant's own number, shift by shift? Two views: the plant's export against
 *  what we compute from it (brief 161), and, with ?view=live, our live number against theirs (brief 369). */
import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { PageQuestion } from "@/components/ui/page-parts";
import { Badge, Input, cx } from "@/components/ui/primitives";
import { getLine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { LineTabs } from "@/features/lines/line-tabs";
import { getKpiCheck } from "@/features/kpi-check/api";
import { KpiCheckView } from "@/features/kpi-check/kpi-check-view";
import { getLiveCheck } from "@/features/kpi-check/live-api";
import { LiveView } from "@/features/kpi-check/live-view";
import { API_CONFIGURED } from "@/lib/api";
import { useKpiLiveT } from "@/lib/i18n/kpilive";

function KpiCheckInner() {
  const { id } = useParams<{ id: string }>();
  const live = useSearchParams().get("view") === "live";
  const { t } = useKpiLiveT();
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [changed, setChanged] = useState(0);
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    return { line, plant: await getPlant(line.plant_id) };
  }, [id]);
  const lineName = ctx.data?.line.name ?? "";
  const range = { from: from ? `${from}T00:00:00Z` : undefined, to: to ? `${to}T23:59:59Z` : undefined };
  const check = useLoad(
    () => (lineName && !live ? getKpiCheck(id, lineName, range) : Promise.resolve(null)),
    [id, lineName, from, to, live]);
  const shifts = useLoad(
    () => (lineName && live ? getLiveCheck(id, lineName, range) : Promise.resolve(null)),
    [id, lineName, from, to, live, changed]);

  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, plant } = ctx.data;
  const href = `/lines/${encodeURIComponent(line.id)}/kpi-check`;
  const view = (to: string, on: boolean, label: string) => (
    <Link href={to} aria-current={on ? "page" : undefined}
      className={cx("inline-flex min-h-10 items-center rounded-md px-3 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
        on ? "bg-accent-soft font-semibold text-accent-strong" : "text-ink-muted hover:bg-surface-sunken")}>
      {label}
    </Link>
  );
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` },
        { label: line.name, href: `/lines/${encodeURIComponent(line.id)}` },
        { label: live ? t("kpilive.crumb") : "KPI check" },
      ]} />
      <PageQuestion context={<>{plant.name} · {line.name}</>}
        question={live ? t("kpilive.question") : "Does Racklore's OEE match the plant's own number?"}
        note={live ? t("kpilive.note") : "Every shift: the plant's value next to Racklore's, the inputs and the formula. Misses are shown, not hidden."}
        action={
          <div className="flex flex-wrap items-end gap-2">
            {!API_CONFIGURED && <Badge tone="info">{live ? t("kpilive.sample") : "Sample data"}</Badge>}
            <label className="text-xs text-ink-muted">{live ? t("kpilive.from") : "From"}
              <Input type="date" className="mt-0.5 h-10 w-40" value={from} onChange={(e) => setFrom(e.target.value)} />
            </label>
            <label className="text-xs text-ink-muted">{live ? t("kpilive.to") : "To"}
              <Input type="date" className="mt-0.5 h-10 w-40" value={to} onChange={(e) => setTo(e.target.value)} />
            </label>
          </div>
        } />
      <LineTabs lineId={line.id} />
      <nav aria-label={t("kpilive.view_label")} className="mb-4 flex flex-wrap gap-1">
        {view(href, !live, t("kpilive.view_export"))}
        {view(`${href}?view=live`, live, t("kpilive.view_live"))}
      </nav>
      {live ? (
        shifts.error != null ? <ErrorNotice error={shifts.error} />
          : !shifts.data ? <SkeletonRows rows={6} label={t("kpilive.loading")} />
          : <LiveView data={shifts.data} lineId={line.id} onChanged={() => setChanged((n) => n + 1)} />
      ) : check.error != null ? <ErrorNotice error={check.error} />
        : !check.data ? <SkeletonRows rows={6} label="Loading the KPI check" />
        : <KpiCheckView data={check.data} />}
    </div>
  );
}

export default function LineKpiCheckPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><KpiCheckInner /></Suspense>;
}
