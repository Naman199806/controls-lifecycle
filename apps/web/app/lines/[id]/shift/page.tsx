"use client";
/** Shift handover for one line (brief 93): the last ended shift's report (built automatically when due), earlier
 *  reports, build on demand. /lines/{id}/shift?report={reportId} opens one report. */
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, ButtonLink, Card, CardHeader, EmptyState, PageHeader, cx } from "@/components/ui/primitives";
import { LineTabs } from "@/features/lines/line-tabs";
import { getLine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { buildShiftReport, getShiftOverview, getShiftReport } from "@/features/shift/api";
import { meetingHref, reportStatusText, shiftHref, windowText } from "@/features/shift/logic";
import { ReportView } from "@/features/shift/report-view";
import type { ShiftReport } from "@/features/shift/types";
import { API_CONFIGURED } from "@/lib/api";

function ShiftInner() {
  const { id } = useParams<{ id: string }>();
  const search = useSearchParams();
  const router = useRouter();
  const wanted = search.get("report");
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    return { line, plant: await getPlant(line.plant_id) };
  }, [id]);
  const lineName = ctx.data?.line.name ?? "";
  const ov = useLoad(() => (lineName ? getShiftOverview(id, lineName) : Promise.resolve(null)), [id, lineName]);
  const reportId = wanted ?? ov.data?.last_report?.id ?? null;
  const rep = useLoad(() => (reportId ? getShiftReport(reportId) : Promise.resolve(null)), [reportId]);
  const [override, setReport] = useState<ShiftReport | null>(null);
  // A report changed here (edit, sign, build) wins over the loaded one while it is the one on screen.
  const report = override && (!reportId || override.id === reportId) ? override : rep.data;
  const [building, setBuilding] = useState(false);
  const [buildError, setBuildError] = useState<unknown>(null);
  const autoBuilt = useRef(false);

  async function build(shift: "last" | "current") {
    setBuilding(true);
    setBuildError(null);
    try {
      const r = await buildShiftReport(id, shift);
      setReport(r);
      router.replace(shiftHref(id, r.id));
      ov.reload();
    } catch (e) { setBuildError(e); } finally { setBuilding(false); }
  }

  // Auto-build at shift end: the last ended shift has no report yet, so build it once on open.
  useEffect(() => {
    if (ov.data?.needs_build && !wanted && !autoBuilt.current) {
      autoBuilt.current = true;
      void build("last");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ov.data?.needs_build, wanted]);

  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, plant } = ctx.data;
  const o = ov.data;
  return (
    <div className="mx-auto max-w-[1400px]">
      <div className="print:hidden">
        <Breadcrumbs items={[
          { label: "Plants", href: "/plants" },
          { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` },
          { label: line.name, href: `/lines/${encodeURIComponent(line.id)}` },
          { label: "Shift handover" },
        ]} />
      </div>
      <PageHeader eyebrow={plant.name} title={`${line.name} · Shift handover`}
        description="Built from data we already hold: MES counts and stops, incidents, process flags, parts and actions. The outgoing lead checks and signs; the incoming lead acknowledges."
        actions={
          <div className="flex flex-wrap items-center gap-2 print:hidden">
            {!API_CONFIGURED && <Badge tone="info">Sample data</Badge>}
            <ButtonLink href={meetingHref(line.id)}>Daily meeting</ButtonLink>
            <Button disabled={building || !o?.current} onClick={() => build("current")}>Report on the running shift</Button>
          </div>
        } />
      <div className="print:hidden"><LineTabs lineId={line.id} /></div>
      <div className="grid gap-6 xl:grid-cols-[1fr_280px]">
        <div className="min-w-0 space-y-4">
          {buildError != null && <ErrorNotice error={buildError} />}
          {ov.error != null ? <ErrorNotice error={ov.error} />
            : building ? <SkeletonRows rows={6} label="Building the shift report" />
            : rep.error != null ? <ErrorNotice error={rep.error} />
            : report ? <ReportView report={report} onChange={setReport} />
            : !o || (reportId && !rep.data) ? <SkeletonRows rows={6} label="Loading the shift report" />
            : (
              <EmptyState title="No shift report yet"
                body={o.last_ended ? "Build the report for the last shift from the data we hold." : "No shift of this line has ended yet."}
                action={o.last_ended ? <Button variant="primary" onClick={() => build("last")}>Build the report</Button> : undefined} />
            )}
        </div>
        <aside className="space-y-4 print:hidden">
          {o && (
            <Card>
              <CardHeader title="Shifts" subtitle={o.calendar.is_default ? "Default calendar (UTC)" : `Time zone ${o.calendar.tz}`} />
              <div className="space-y-1 px-4 py-3 text-sm">
                <p><span className="text-ink-muted">Now:</span> {o.current ? `${o.current.name} (${windowText(o.current.start, o.current.end)})` : "between shifts"}</p>
                <p><span className="text-ink-muted">Last ended:</span> {o.last_ended ? o.last_ended.name : "none"}</p>
                <p><span className="text-ink-muted">Plan per shift:</span> {o.calendar.planned_output ?? "not set"}</p>
              </div>
            </Card>
          )}
          <Card>
            <CardHeader title="Recent reports" />
            {!o ? <SkeletonRows rows={3} /> : o.reports.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">None yet.</p> : (
              <ul className="divide-y divide-line">
                {o.reports.map((r) => (
                  <li key={r.id}>
                    <Link href={shiftHref(line.id, r.id)} aria-current={r.id === report?.id ? "page" : undefined}
                      className={cx("block px-4 py-2 text-sm hover:bg-surface-sunken", r.id === report?.id && "bg-accent-soft")}>
                      <span className="font-medium text-ink">Shift {r.shift_name} · {r.shift_day}</span>
                      <span className="block text-xs text-ink-muted">
                        {reportStatusText(r.status)}{r.red_tiles.length > 0 && ` · red: ${r.red_tiles.join(", ")}`}
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </aside>
      </div>
    </div>
  );
}

export default function LineShiftPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><ShiftInner /></Suspense>;
}
