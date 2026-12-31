"use client";
/** Handover for one line (briefs 93, 180): the last ended shift's handover (built when due), earlier ones, and the
 *  daily meeting as ?view=day (all shifts of the last 24 h, decisions and owners). ?screen=tv is the meeting-room
 *  screen. /lines/{id}/shift?report={reportId} opens one handover. The old /meeting URL redirects here. */
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, ButtonLink, Card, CardHeader, EmptyState, PageHeader, cx } from "@/components/ui/primitives";
import { AreaFilter } from "@/features/line-areas/area-filter";
import { ShiftAreaView } from "@/features/line-areas/shift-area-view";
import { useLineArea } from "@/features/line-areas/use-line-area";
import { LineTabs } from "@/features/lines/line-tabs";
import { useT } from "@/lib/i18n/use-locale";
import { getLine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { buildShiftReport, getMeetingBoard, getShiftOverview, getShiftReport } from "@/features/shift/api";
import { DayView } from "@/features/shift/day-view";
import { handoverHref } from "@/features/shift/handover";
import { HandoverView } from "@/features/shift/handover-view";
import { reportStatusText, shiftHref, windowText } from "@/features/shift/logic";
import { MeetingBoardView } from "@/features/shift/meeting-board";
import type { ShiftReport } from "@/features/shift/types";
import { getWhatChanged } from "@/features/what-changed/api";
import { API_CONFIGURED } from "@/lib/api";

const TV_REFRESH_MS = 60_000;

function ShiftInner() {
  const { id } = useParams<{ id: string }>();
  const search = useSearchParams();
  const router = useRouter();
  const wanted = search.get("report");
  const day = search.get("view") === "day";
  const tv = day && search.get("screen") === "tv";
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    return { line, plant: await getPlant(line.plant_id) };
  }, [id]);
  const lineName = ctx.data?.line.name ?? "";
  const ov = useLoad(() => (lineName ? getShiftOverview(id, lineName) : Promise.resolve(null)), [id, lineName]);
  const reportId = wanted ?? ov.data?.last_report?.id ?? null;
  const rep = useLoad(() => (reportId && !day ? getShiftReport(reportId) : Promise.resolve(null)), [reportId, day]);
  const changes = useLoad(() => getWhatChanged(id).catch(() => null), [id]);
  const board = useLoad(() => (tv && lineName ? getMeetingBoard(id, lineName) : Promise.resolve(null)), [id, lineName, tv]);
  const [override, setReport] = useState<ShiftReport | null>(null);
  // A report changed here (edit, sign, acknowledge, build) wins over the loaded one while it is on screen.
  const report = override && (!reportId || override.id === reportId) ? override : rep.data;
  const [building, setBuilding] = useState(false);
  const [buildError, setBuildError] = useState<unknown>(null);
  const autoBuilt = useRef(false);
  const asked = useRef(0);                    // only the handover asked for last is shown: a slower one never replaces it
  const reloadBoard = board.reload;
  const areas = useLineArea(id);
  const { t } = useT();

  async function build(shift: "last" | "current") {
    const mine = ++asked.current;
    setBuilding(true);
    setBuildError(null);
    try {
      const r = await buildShiftReport(id, shift);
      if (mine !== asked.current) return;
      setReport(r);
      router.replace(shiftHref(id, r.id));
      ov.reload();
    } catch (e) { if (mine === asked.current) setBuildError(e); } finally { if (mine === asked.current) setBuilding(false); }
  }

  // Auto-build at shift end: the last ended shift has no report yet, so build it once on open.
  useEffect(() => {
    if (ov.data?.needs_build && !wanted && !day && !autoBuilt.current && !asked.current) {
      autoBuilt.current = true;
      void build("last");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ov.data?.needs_build, wanted, day]);

  useEffect(() => {
    if (!tv) return;
    const t = setInterval(reloadBoard, TV_REFRESH_MS);
    return () => clearInterval(t);
  }, [tv, reloadBoard]);

  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, plant } = ctx.data;
  const o = ov.data;

  if (tv) {
    return (
      <div className="mx-auto max-w-[1800px]">
        <header className="mb-6 flex flex-wrap items-end justify-between gap-3">
          <div>
            <p className="text-lg text-ink-muted">{plant.name} · daily meeting · {board.data?.today ?? ""}</p>
            <h1 className="text-4xl font-semibold text-ink">{line.name}</h1>
          </div>
          <ButtonLink href={handoverHref(line.id, { day: true })} size="sm">Leave big screen</ButtonLink>
        </header>
        {board.error != null ? <ErrorNotice error={board.error} />
          : !board.data ? <SkeletonRows rows={8} label="Loading the meeting board" />
          : <MeetingBoardView board={board.data} big onReload={reloadBoard} />}
      </div>
    );
  }

  const watchFromChanges = (changes.data?.result.changes ?? [])
    .filter((c) => c.metric === "repeat_stops" && c.direction === "up")
    .map((c) => ({ id: `wc-${c.key}`, label: "", text: c.headline, href: null }));

  return (
    <div className="mx-auto max-w-[1400px]">
      <div className="print:hidden">
        <Breadcrumbs items={[
          { label: "Plants", href: "/plants" },
          { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` },
          { label: line.name, href: `/lines/${encodeURIComponent(line.id)}` },
          { label: "Handover" },
        ]} />
      </div>
      <PageHeader eyebrow={line.name} title={day ? "Daily meeting" : "Shift handover"}
        description={day ? "Every shift of the last 24 hours on one page, then the decisions and who owns them."
          : "What stopped, what was fixed, what is still open and what to watch, from the data we already hold. The outgoing supervisor signs; the incoming supervisor acknowledges."}
        actions={
          <div className="flex flex-wrap items-center gap-2 print:hidden">
            {!API_CONFIGURED && <Badge tone="info">Sample data</Badge>}
            {day ? <>
              <ButtonLink href={handoverHref(line.id)}>Shift handover</ButtonLink>
              <ButtonLink href={`${handoverHref(line.id, { day: true })}&screen=tv`} variant="primary">Big screen</ButtonLink>
            </> : <>
              <ButtonLink href={handoverHref(line.id, { day: true })}>Daily meeting</ButtonLink>
              <ButtonLink href={`/lines/${encodeURIComponent(line.id)}/handover`}>Handover from live data</ButtonLink>
              <Button disabled={building || !o?.current} onClick={() => build("current")}>Handover for the running shift</Button>
            </>}
          </div>
        } />
      <div className="print:hidden"><LineTabs lineId={line.id} /></div>
      {day ? (areas.data.offered && <p className="mb-3 text-sm text-ink-muted">{t("area.meeting_whole")}</p>) : <AreaFilter state={areas} />}
      {day ? (
        o ? <DayView lineId={line.id} lineName={line.name} overview={o} />
          : ov.error != null ? <ErrorNotice error={ov.error} /> : <SkeletonRows rows={6} label="Loading the shifts" />
      ) : (
        <div className="grid gap-6 xl:grid-cols-[1fr_280px]">
          <div className="min-w-0 space-y-4">
            {buildError != null && <ErrorNotice error={buildError} />}
            {ov.error != null ? <ErrorNotice error={ov.error} />
              : building ? <SkeletonRows rows={6} label="Building the handover" />
              : rep.error != null ? <ErrorNotice error={rep.error} />
              : report && areas.scope ? <ShiftAreaView reportId={report.id} scope={areas.scope} />
              : report ? <HandoverView report={report} onChange={setReport} extraWatch={watchFromChanges} />
              : !o || (reportId && !rep.data) ? <SkeletonRows rows={6} label="Loading the handover" />
              : (
                <EmptyState title="No handover yet"
                  body={o.last_ended ? "Build the handover for the last shift from the data we hold." : "No shift of this line has ended yet."}
                  action={o.last_ended ? <Button variant="primary" onClick={() => build("last")}>Build the handover</Button> : undefined} />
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
              <CardHeader title="Recent handovers" />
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
      )}
    </div>
  );
}

export default function LineShiftPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><ShiftInner /></Suspense>;
}
