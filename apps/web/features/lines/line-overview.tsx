"use client";
/**
 * Line › Overview (brief 143): the answer first. "How is this line doing this week?" answered in one sentence
 * (minutes lost to stops against the baseline week), status now, three key numbers, the open stops, and the
 * biggest loss with what is being done about it. Everything else (OEE cockpit, do-today list, lifecycle roll-up,
 * problem solving) sits under "Show details". Numbers come from the server's fixed rule (brief 141 /focus/home,
 * the plant's own CMMS history); nothing here is written by an AI. Read-only toward plant systems.
 */
import dynamic from "next/dynamic";
import Link from "next/link";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Menu } from "@/components/ui/menu";
import { Answer, Details, KeyNumber, KeyNumbers, PageQuestion, StatusDot } from "@/components/ui/page-parts";
import { ButtonLink, EmptyState, Skeleton } from "@/components/ui/primitives";
import { LineCockpit } from "@/features/cockpit/cockpit";
import { getFocusHome } from "@/features/focus/api";
import { AreaFilter, useScopeText } from "@/features/line-areas/area-filter";
import { useLineArea } from "@/features/line-areas/use-line-area";
import { useT } from "@/lib/i18n/use-locale";
import { dayLabel, isWeek } from "@/features/focus/logic";
import { formatMetric, minutesText } from "@/features/metric-source/format";
import { openActionItems } from "@/features/incidents/api";
import { newIncidentHref } from "@/features/incidents/logic";
import { getLineLive } from "@/features/live/api";
import { ActOnThis } from "@/features/fix-check/act-on-this";
import { lineHubLinks } from "@/features/machines/hub-links";
import { HierarchyStats } from "@/features/plants/plant-stats";
import { addCounts } from "@/features/plants/rollup";
import { loadLineMachines } from "@/features/plants/rollup-load";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { PageSkeleton } from "@/components/ui/skeleton";
import { useLoad } from "@/features/plants/use-load";
import { LifecycleSourceNote } from "@/features/risk/lifecycle-source";
import { DowntimeSource } from "@/components/metric/downtime-source";
import { WorkOrdersAlone } from "@/components/metric/work-orders-alone";
import { lineAnswer, liveSummary, lossAction, numberChange } from "./answer";
import type { LineCtx } from "./line-frame";
import { HandoverWaitingBanner } from "@/features/handover/waiting-banner";
import { LineTabs } from "./line-tabs";
import { OpenStopsTable } from "./open-stops-table";

// Brief 245: the cards under the answer load after first paint (with the skeleton rows while they do).
const cardLoading = () => <SkeletonRows rows={2} />;
// only a line with nothing on it yet shows this, and it brings the pilot steps and the manual upload with it
const FirstDayEmpty = dynamic(() => import("@/features/onboarding/first-day-empty").then((m) => m.FirstDayEmpty), { loading: cardLoading });
const FixesThisMonth = dynamic(() => import("@/features/fix-check/fixes-list").then((m) => m.FixesThisMonth), { loading: cardLoading });
const RecentSource = dynamic(() => import("@/features/data-source/recent-source"), { loading: () => null });   // brief 373: its own fallback, or the page blanks while it loads
const LineGapsCard = dynamic(() => import("@/features/kpis/line-gaps-card").then((m) => m.LineGapsCard));
const LineMapCard = dynamic(() => import("@/features/line-setup/line-map-card").then((m) => m.LineMapCard), { loading: cardLoading });
const StopReasonCoverageCard = dynamic(() => import("@/features/stop-reasons/coverage-card").then((m) => m.StopReasonCoverageCard), { loading: cardLoading });
const LineProblemSolvingCard = dynamic(() => import("@/features/problem-reports/line-problem-solving-card").then((m) => m.LineProblemSolvingCard), { loading: cardLoading });
const TemporaryRepairs = dynamic(() => import("@/features/carry/temporary-list").then((m) => m.TemporaryRepairs));
const KeyFactsOnHome = dynamic(() => import("@/features/line-book/key-facts").then((m) => m.KeyFactsOnHome), { loading: cardLoading });

const enc = encodeURIComponent;

export function LineOverviewPage({ line, plant, machines }: LineCtx) {
  const areas = useLineArea(line.id);
  const { scope } = areas;
  const scopeText = useScopeText();
  const { t } = useT();
  const only = scope ? scopeText(scope) : null;
  const home = useLoad(() => (areas.ready ? getFocusHome(line.id, areas.area) : new Promise<never>(() => {})), [line.id, areas.ready, areas.area]);
  const shownMachines = machines && scope ? machines.filter((m) => scope.holds(m.id)) : machines;
  const ids = shownMachines?.map((m) => m.id).join(",") ?? null;
  const live = useLoad(async () => (shownMachines ? getLineLive(line.id, line.name, 0, shownMachines.map((m) => ({ id: m.id, name: m.name }))) : null), [line.id, line.name, ids]);
  const top = home.data?.fix_first[0] ?? null;
  const doing = useLoad(async () => {
    if (!home.data) return null;
    const actions = top?.machine_id ? await openActionItems(top.machine_id).catch(() => []) : [];
    return lossAction(top, [
      ...home.data.open_stops.map((s) => ({ title: s.title, machine_id: s.machine_id, href: `/incidents/${enc(s.id)}` })),
      ...actions.map((a) => ({ title: a.title, machine_id: a.machine_id, href: a.incident_href })),
    ]);
  }, [home.data]);
  const elsewhere = (home.data as { open_stops_elsewhere?: number } | null)?.open_stops_elsewhere ?? 0;

  const answer = home.data ? lineAnswer(home.data.numbers, home.data.week.stops, home.data.week.days === 7 ? null : { week: home.data.week.label, baseline: home.data.baseline.label },
    { week: home.data.downtime?.source, baseline: home.data.baseline_source }) : null;
  // The server sends every machine of the line: the area's own are picked here.
  const now = live.data ? liveSummary(scope ? live.data.machines.filter((m) => scope.holds(m.id)) : live.data.machines) : null;
  const links = lineHubLinks(line.id);
  const weekly = home.data ? isWeek(home.data.week) : true;
  return (
    <>
      <PageQuestion context={<>{plant.name} · {line.name}</>} question={`How is ${line.name} doing this week?`}
        action={<ButtonLink href={newIncidentHref({})} variant="primary" className="min-h-11 md:min-h-0">Log a stop</ButtonLink>}
        secondary={<Menu label="More actions" align="end" buttonLabel={<span className="text-sm">More actions</span>}
          buttonClassName="h-11 border border-line bg-surface px-3 font-medium text-ink shadow-card hover:border-line-strong md:h-10"
          items={[
            { label: "Ask the line", href: `/lines/${enc(line.id)}/ask` },
            { label: "Add a machine", href: `/lines/${enc(line.id)}/equipment#add-machine` },
            { separator: true },
            ...links.map((l) => ({ label: l.label, href: l.href })),
          ]} />} />
      <LineTabs lineId={line.id} />
      <AreaFilter state={areas} />
      <HandoverWaitingBanner lineId={line.id} />

      {/* Brief 239: the cards load behind one placeholder and appear together, so none is pushed down by one above. */}
      {!home.data && home.error == null && <PageSkeleton shape="detail" label="Loading this week" />}
      <div className={home.data || home.error != null ? "contents" : "hidden"}>
      {home.error != null ? <ErrorNotice error={home.error} /> : !answer ? <Skeleton className="mb-4 h-16" /> : (
        <Answer tone={answer.tone} source={home.data ? (isWeek(home.data.week)
          ? <>Last 7 days ({home.data.week.stops} stops) against {home.data.baseline.label.toLowerCase()}, scaled to a week.</>
          : <>{home.data.week.label} ({home.data.week.stops} stops) against {home.data.baseline.label.toLowerCase()} ({home.data.baseline.stops} stops). The same windows as Results.</>) : null}>
          {only ? `${only}: ${answer.text}` : answer.text}
        </Answer>
      )}
      {home.data?.downtime && <div className="-mt-2 mb-4"><DowntimeSource down={home.data.downtime} lineId={line.id} sourceLine={null} /><WorkOrdersAlone figures={home.data.work_orders_only} /></div>}
      <p className={`andon ${now?.state === "running" ? "andon-run" : now?.state === "stopped" ? "andon-stop" : now?.state === "idle" ? "andon-warn" : ""} mb-4 flex flex-wrap items-center gap-2 rounded-md border border-line bg-surface py-2 pl-5 pr-3 text-sm text-ink-muted`} aria-label="Status now">
        <span className="font-medium text-ink">Now{only ? ` (${only})` : ""}:</span>
        {now ? <Link href={`/lines/${enc(line.id)}/equipment`} className="hover:underline"><StatusDot state={now.state} label={now.text} /></Link>
          : live.error != null ? "No live signal" : <span className="inline-block h-4 w-48 rounded bg-surface-sunken" />}
      </p>

      {home.data && (
        <KeyNumbers label={`${weekly ? "This week against the baseline" : "The pilot against its baseline"}${only ? ` · ${only}` : ""}`}>
          {home.data.numbers.slice(0, 3).map((n) => (
            <KeyNumber key={n.key} label={n.label.replace(/ (this week|in the pilot)$/, "")}
              period={only ? `${weekly ? "this week" : "the pilot"} · ${only}` : weekly ? "this week" : "the pilot"}
              value={formatMetric(n.this_week, n.unit).replace(/ (min|stops?)$/, "")} unit={n.unit === "minutes" ? "min" : n.this_week === 1 ? "stop" : n.unit}
              change={numberChange(n)} tone={n.better == null ? undefined : n.better ? "good" : "bad"} />
          ))}
        </KeyNumbers>
      )}

      {scope && <p className="mb-3 text-sm text-ink-muted" data-testid="area-no-oee">{t("area.no_oee")}</p>}
      {areas.ready && <StopReasonCoverageCard lineId={line.id} area={areas.area} scope={only} />}
      {scope && <p className="mb-2 text-sm font-semibold text-ink-muted">{t("area.whole_caption")}</p>}
      <LineGapsCard lineId={line.id} lineName={line.name} />
      <LineMapCard lineId={line.id} />
      <TemporaryRepairs lineId={line.id} />

      <div className="mb-5 grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <section aria-labelledby="open-stops-h" className="min-w-0 rounded-lg border border-line bg-surface shadow-card">
          <h2 id="open-stops-h" className="border-b border-line px-4 py-3 text-sm font-semibold text-ink">Open stops{only && <span className="font-normal text-ink-muted"> · {only}</span>}</h2>
          {scope && elsewhere > 0 && (
            <p className="flex flex-wrap items-center gap-2 border-b border-line bg-accent-soft px-4 py-2 text-sm text-ink" data-testid="stops-elsewhere">
              {t(elsewhere === 1 ? "area.stops_elsewhere_one" : "area.stops_elsewhere_other", { n: elsewhere })}
              <button type="button" className="min-h-11 font-semibold underline md:min-h-0" onClick={() => areas.pick(null)}>{t("area.show_whole")}</button>
            </p>
          )}
          {!home.data ? <div className="p-4"><SkeletonRows rows={2} label="Loading open stops" /></div> : home.data.open_stops.length === 0 && home.data.week.stops + home.data.baseline.stops === 0 ? (
            <div className="p-4"><FirstDayEmpty kind="stops" lineId={line.id} /></div>
          ) : home.data.open_stops.length === 0 ? (
            <div className="p-4"><EmptyState title="No open stops" body="When a machine stops, log it here so the fix and its cause are kept for next time."
              action={<ButtonLink href={newIncidentHref({})} variant="secondary">Log a stop</ButtonLink>} /></div>
          ) : (
            <OpenStopsTable stops={home.data.open_stops} lineId={line.id} />
          )}
        </section>

        <section aria-labelledby="loss-h" className="min-w-0 max-lg:order-first rounded-lg border border-line bg-surface px-4 py-3 shadow-card">
          <h2 id="loss-h" className="text-sm font-semibold text-ink">Biggest loss{only && <span className="font-normal text-ink-muted"> · {only}</span>}{home.data?.loss_window ? <span className="font-normal text-ink-muted"> · {home.data.loss_window.label}</span> : null}</h2>
          {!home.data ? <SkeletonRows rows={2} label="Loading the biggest loss" /> : !top ? (
            <p className="mt-2 text-sm text-ink-muted">No repeated fault yet. Import the line&apos;s work orders (<Link className="text-accent-strong underline" href="/add-data">Add data</Link>) to see what costs the most time.</p>
          ) : (
            <div className="mt-2 space-y-2">
              <p className="text-sm text-ink">
                <span className="font-medium">{top.fault}</span> on {top.machine_id ? <Link className="underline" href={`/machines/${enc(top.machine_id)}`}>{top.machine}</Link> : top.machine}
                <span className="text-ink-muted"> · {top.stops} stops, {minutesText(top.downtime_minutes)} down, last on {dayLabel(top.last_stop)}</span>
              </p>
              <ActOnThis loss={{ fault: top.fault, machineId: top.machine_id, machine: top.machine, minutes: top.downtime_minutes, stops: top.stops }} lineId={line.id} lineName={line.name} />
              {doing.data && (doing.data.href
                ? <p className="text-sm"><Link href={doing.data.href} className="text-accent-strong hover:underline">{doing.data.text}</Link></p>
                : <p className="text-sm text-ink-muted">{doing.data.text} {top.machine_id && <Link className="text-accent-strong underline" href={`/machines/${enc(top.machine_id)}/history`}>See its history</Link>}</p>)}
            </div>
          )}
        </section>
      </div>

      {scope && <p className="mb-2 text-sm font-semibold text-ink-muted">{t("area.whole_caption")}</p>}
      <FixesThisMonth lineId={line.id} />

      <KeyFactsOnHome line={line.id} />
      <Details hint="OEE, today's list, lifecycle of the machines, problem solving">
        <div className="flex justify-end"><LifecycleSourceNote /></div>
        {/* brief 220: these are closed by default and slow to build, so they load after the answer, not with it */}
        {home.data || home.error != null ? (
          <>
            {scope && <p className="text-sm font-semibold text-ink-muted">{t("area.whole_caption")}</p>}
            <LineCockpit lineId={line.id} />
            <LineMachinesRollup lineId={line.id} />
            <LineProblemSolvingCard lineId={line.id} />
          </>
        ) : <SkeletonRows rows={2} label="Loading details" />}
        {home.data && <p className="text-xs text-ink-muted">How the numbers are counted: {home.data.method}</p>}
      </Details>
      {/* brief 373: last, so it pushes nothing down on a phone or when it arrives */}
      <RecentSource lineId={line.id} days={7} />
      </div>
    </>
  );
}

function LineMachinesRollup({ lineId }: { lineId: string }) {
  const rows = useLoad(() => loadLineMachines(lineId), [lineId]);
  if (rows.error != null) return <ErrorNotice error={rows.error} />;
  if (!rows.data) return <SkeletonRows rows={2} label="Loading the machines' lifecycle" />;
  const r = rows.data;
  return (
    <HierarchyStats statuses={addCounts(r.map((m) => m.statuses))} items={[
      { label: "Machines", value: r.length },
      { label: "Devices", value: r.reduce((n, m) => n + m.devices, 0) },
      { label: "Spares covered", value: r.reduce((n, m) => n + m.coverage.exact, 0) },
    ]} />
  );
}
