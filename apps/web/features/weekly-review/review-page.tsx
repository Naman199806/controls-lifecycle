"use client";
/** The weekly line review (brief 212): how did the line do, where did the minutes go, what did we fix and did it hold,
 *  what's next. One page per line per week, the frozen snapshot when the worker made one. Print it to PDF
 *  (print stylesheet) or run the meeting full screen. Fixed rules decide every number; sample data is labelled sample. */
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useRef, useState, type ReactNode } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { PageQuestion } from "@/components/ui/page-parts";
import { Badge, Button, Card, CardHeader } from "@/components/ui/primitives";
import { getLine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { LineTabs } from "@/features/lines/line-tabs";
import { ClockNote } from "@/features/source-clock/lazy";
import { Tabs } from "@/components/ui/tabs";
import { ReviewView } from "@/features/review/review-view";
import { CarriedReview } from "@/features/carry/review-section";
import { getReview } from "./api";
import { SECTION_TITLE, neighbour, reviewHref, statusBadges } from "./logic";
import { useMe } from "@/features/tickets/store";
import { MeetingPanel } from "./meeting-panel";
import { MeetingMode } from "./meeting-mode";
import { useMeeting } from "./use-meeting";
import { BookSection, ChangedCard, FixesSection, LossesSection, ProjectsSection, SummarySection, TicketsSection, TrustNotice } from "./sections";
import type { Review, SectionKey } from "./types";

/** Print: the app's own chrome and the controls are hidden; sections stay whole across pages. */
const PRINT_CSS = "@media print{[data-shell-chrome],[data-print-hide]{display:none !important}body{background:#fff !important}#main{padding:0 !important}[data-review-section]{break-inside:avoid}}";

function Section({ k, children }: { k: SectionKey; children: ReactNode }) {
  return <Card data-review-section={k} aria-label={SECTION_TITLE[k]}><CardHeader title={SECTION_TITLE[k]} /><div className="px-4 py-3">{children}</div></Card>;
}

function ReviewBody({ r }: { r: Review }) {
  return (
    <div className="space-y-4">
      <TrustNotice r={r} />
      <ChangedCard r={r} />
      <Section k="summary"><SummarySection r={r} /></Section>
      <Section k="losses"><LossesSection r={r} /></Section>
      <Section k="fixes"><FixesSection r={r} /></Section>
      <Section k="tickets"><TicketsSection r={r} /></Section>
      <Section k="projects"><ProjectsSection r={r} /></Section>
      <Section k="book"><BookSection r={r} /></Section>
      <Section k="actions"><p className="text-sm text-ink-muted" data-print-hide>Run the meeting full screen to add action items: each becomes a ticket with an owner and a due date.</p><p className="hidden text-sm text-ink-muted print:block">Action items from the meeting are tickets on this line.</p></Section>
      <p className="text-xs text-ink-faint">{r.report.reference} Generated {r.report.generated_at.slice(0, 16).replace("T", " ")} UTC.</p>
    </div>
  );
}

function Inner() {
  const { id } = useParams<{ id: string }>();
  const q = useSearchParams();
  const router = useRouter();
  const week = q.get("week");
  const meeting = q.get("meeting") === "1";
  const [tab, setTab] = useState(meeting ? "meeting" : q.get("tab") ?? "review");
  const [modeOpen, setModeOpen] = useState(meeting);
  const me = useMe();
  const meetingButton = useRef<HTMLButtonElement>(null);
  const ctx = useLoad(async () => { const line = await getLine(id); return { line, plant: await getPlant(line.plant_id) }; }, [id]);
  const review = useLoad(() => getReview(id, week), [id, week]);
  // the meeting is opened (and its agenda built) only when someone looks at the agenda or starts the meeting
  const meet = useMeeting({ kind: "line", ref: id, name: ctx.data?.line.name, plantId: ctx.data?.line.plant_id }, review.data?.report.week.monday ?? null, me.name,
    !!ctx.data && !!review.data && (tab === "meeting" || modeOpen));
  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, plant } = ctx.data;
  const r = review.data;
  const older = r ? neighbour(r.weeks, r.report.week.monday, -1) : null;
  const newer = r ? neighbour(r.weeks, r.report.week.monday, 1) : null;
  return (
    <div className="mx-auto max-w-[1400px]">
      <style>{PRINT_CSS}</style>
      <div data-print-hide>
        <Breadcrumbs items={[
          { label: "Plants", href: "/plants" }, { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` },
          { label: line.name, href: `/lines/${encodeURIComponent(line.id)}` }, { label: "Weekly review" },
        ]} />
        <PageQuestion context={<>{plant.name} · {line.name}</>} question={`How did ${line.name} do this week?`}
          action={r && (
            <div className="flex flex-wrap items-center gap-2">
              <Button size="sm" onClick={() => window.print()} className="min-h-11 md:min-h-0">Save as PDF</Button>
              <Button ref={meetingButton} size="sm" variant="primary" onClick={() => setModeOpen(true)} className="min-h-11 md:min-h-0">Start meeting mode</Button>
            </div>)} />
        <LineTabs lineId={line.id} />
        <ClockNote lineId={line.id} />
      </div>
      {review.error != null ? <ErrorNotice error={review.error} />
        : !r ? <SkeletonRows rows={8} label="Loading the weekly review" /> : (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 data-testid="week-title" className="text-lg font-semibold text-ink">{r.report.week.label} <span className="font-normal text-ink-muted">· {r.report.week.monday} to {r.report.week.sunday}</span></h2>
                <p className="mt-1 flex flex-wrap gap-1.5">{statusBadges(r).map((b) => <Badge key={b.key} tone={b.tone}>{b.label}</Badge>)}</p>
              </div>
              <nav aria-label="Week" className="flex items-center gap-2" data-print-hide>
                <Button size="sm" disabled={!older} onClick={() => older && router.push(reviewHref(id, older))} className="min-h-11 md:min-h-0" aria-label="Earlier week">← Earlier</Button>
                <label className="sr-only" htmlFor="review-week">Pick a week</label>
                <select id="review-week" className="h-10 rounded-md border border-line-strong bg-surface px-2 text-sm md:h-8" value={r.report.week.monday}
                  onChange={(e) => router.push(reviewHref(id, e.target.value))}>
                  {r.weeks.map((w) => <option key={w.monday} value={w.monday}>{w.label}{w.snapshot ? " (frozen)" : ""}</option>)}
                </select>
                <Button size="sm" disabled={!newer} onClick={() => newer && router.push(reviewHref(id, newer))} className="min-h-11 md:min-h-0" aria-label="Later week">Later →</Button>
              </nav>
            </div>
            <Tabs label="Weekly review" value={tab} onValueChange={setTab} items={[
              { value: "review", label: "The week", panel: <><CarriedReview lineId={line.id} /><ReviewBody r={r} /></> },
              { value: "meeting", label: "Agenda and meeting", panel: <MeetingPanel meet={meet} onStart={() => setModeOpen(true)} /> },
              { value: "queue", label: "Needs review", panel: <ReviewView /> },
            ]} />
            {modeOpen && meet.meeting && <MeetingMode api={meet} review={r} onExit={() => { setModeOpen(false); requestAnimationFrame(() => meetingButton.current?.focus()); }} />}
          </div>
        )}
      <p className="mt-6 text-xs text-ink-faint" data-print-hide><Link href={`/lines/${encodeURIComponent(line.id)}/kpis`} className="underline-offset-2 hover:underline">Open the full KPI page</Link></p>
    </div>
  );
}

export function LineReviewPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Inner /></Suspense>;
}
