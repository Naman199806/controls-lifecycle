"use client";
/**
 * Home in pilot focus (brief 141): the one number first (downtime minutes this week against the baseline week, mean
 * time to repair, repeat stops), then today's open stops, then what to fix first. Every number comes from the
 * server's fixed rule (routes/focus.py) and the page says how it was computed. Reads only: nothing here writes to a
 * PLC, MES or CMMS, and no AI writes any of it.
 */
import { minutesText } from "@/features/metric-source/format";
import Link from "next/link";
import { MetricValue } from "@/components/metric/metric-value";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, ButtonLink, Card, CardHeader, EmptyState, PageHeader } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import { getFocusHome } from "./api";
import { DowntimeSource } from "@/components/metric/downtime-source";
import { WorkOrdersAlone } from "@/components/metric/work-orders-alone";
import { RESULTS_HREF, lineMainHref } from "./items";
import { changeLabel, changeTone, dayLabel, isWeek, percentChange, severityLabel, windowLabel } from "./logic";
import type { FocusFixFirst, FocusHome as Home, FocusNumber, FocusOpenStop } from "./types";

const enc = encodeURIComponent;

function Change({ n, base }: { n: FocusNumber; base?: string }) {
  const tone = changeTone(n);
  const pct = percentChange(n);
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <Badge tone={tone}>{tone === "success" ? "Better" : tone === "danger" ? "Worse" : "No change"}{pct != null && pct !== 0 && ` · ${pct > 0 ? "+" : ""}${pct}%`}</Badge>
      <span className="text-sm text-ink-muted">{changeLabel(n, base)}</span>
    </span>
  );
}

function OneNumber({ home }: { home: Home }) {
  const read = (n: FocusNumber, value: number | null) => <MetricValue kpi={n.key} unit={n.unit} value={value} period={home.week.label} />;
  const [downtime, ...rest] = home.numbers;
  const weekly = isWeek(home.week);
  const baseWord = weekly ? "baseline week" : "baseline";
  return (
    <Card aria-labelledby="focus-number">
      <div className="grid gap-0 lg:grid-cols-[1.4fr_1fr_1fr]">
        <div className="border-b border-line px-4 py-4 lg:border-b-0 lg:border-r">
          <p id="focus-number" className="text-xs font-medium text-ink-muted">{downtime.label}</p>
          <p className="mt-1 text-4xl font-semibold tabular-nums text-ink">{read(downtime, downtime.this_week)}</p>
          <p className="mt-1 text-sm text-ink-muted">
            {weekly ? "Baseline week" : "Baseline"} <span className="tabular-nums text-ink">{read(downtime, downtime.baseline_week)}</span>
          </p>
          <div className="mt-2"><Change n={downtime} base={baseWord} /></div>
          <div className="mt-2"><DowntimeSource down={home.downtime} lineId={home.line_id} />
<WorkOrdersAlone figures={home.work_orders_only} /></div>
        </div>
        {rest.map((n, i) => (
          <div key={n.key} className={i === 0 ? "border-b border-line px-4 py-4 lg:border-b-0 lg:border-r" : "px-4 py-4"}>
            <p className="text-xs font-medium text-ink-muted">{n.label}</p>
            <p className="mt-1 text-2xl font-semibold tabular-nums text-ink">{read(n, n.this_week)}</p>
            <p className="mt-1 text-sm text-ink-muted">{weekly ? "Baseline week" : "Baseline"} <span className="tabular-nums text-ink">{read(n, n.baseline_week)}</span></p>
            <div className="mt-2"><Change n={n} base={baseWord} /></div>
          </div>
        ))}
      </div>
      <p className="border-t border-line px-4 py-2 text-xs text-ink-faint">
        {weekly
          ? <>This week {windowLabel(home.week)} ({home.week.stops} {home.week.stops === 1 ? "stop" : "stops"}) against the baseline: {home.baseline.label}, {home.baseline.stops} stops, scaled to 7 days.</>
          : <>{home.week.label} ({windowLabel(home.week)}, {home.week.stops} stops) against {home.baseline.label.toLowerCase()} ({windowLabel(home.baseline)}, {home.baseline.stops} stops). The same windows as Results.</>}
      </p>
    </Card>
  );
}

function OpenStops({ stops }: { stops: FocusOpenStop[] }) {
  return (
    <Card>
      <CardHeader title="Open stops" subtitle="Open or being watched on this line, worst first"
        actions={<ButtonLink href="/incidents" size="sm">All stops</ButtonLink>} />
      {stops.length === 0 ? (
        <div className="px-4 pb-4">
          <EmptyState title="No open stops" body="When someone opens a stop on this line, it shows here with the fault and the machine." />
        </div>
      ) : (
        <ul className="divide-y divide-line">
          {stops.map((s) => (
            <li key={s.id}>
              <Link href={`/incidents/${enc(s.id)}`} className="flex min-h-12 items-start justify-between gap-3 px-4 py-3 hover:bg-surface-sunken focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent">
                <span className="min-w-0">
                  <span className="block truncate text-sm font-medium text-ink">{s.title}</span>
                  <span className="mt-0.5 block text-xs text-ink-muted">
                    {s.machine ?? "Line"}{s.fault_code && <> · <span className="font-mono">{s.fault_code}</span></>} · since {dayLabel(s.started_at)} {new Date(s.started_at).toISOString().slice(11, 16)} UTC
                  </span>
                </span>
                <span className="flex shrink-0 flex-col items-end gap-1">
                  <Badge tone={s.severity <= 1 ? "danger" : s.severity === 2 ? "accent" : "neutral"}>{severityLabel(s.severity)}</Badge>
                  {s.status !== "open" && <span className="text-xs text-ink-faint">{s.status}</span>}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function FixFirst({ rows, rule, window }: { rows: FocusFixFirst[]; rule: string; window?: string }) {
  return (
    <Card>
      <CardHeader title="What to fix first" subtitle={window ? `The faults that cost this line the most minutes. ${window}` : "The faults that cost this line the most minutes in the last 30 days"} />
      {rows.length === 0 ? (
        <div className="px-4 pb-4">
          <EmptyState title="Nothing to rank yet" body="Import the line's CMMS work orders (Add data) and the faults that cost the most minutes show here."
            action={<ButtonLink href="/add-data" size="sm">Add data</ButtonLink>} />
        </div>
      ) : (
        <ol className="divide-y divide-line">
          {rows.map((f, i) => (
            <li key={`${f.machine_id ?? f.machine}|${f.fault}`} className="flex items-start gap-3 px-4 py-3">
              <span aria-hidden className="mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-full bg-surface-sunken text-xs font-semibold tabular-nums text-ink">{i + 1}</span>
              <div className="min-w-0 flex-1">
                <p className="text-sm text-ink">
                  <span className="font-medium">{f.machine}</span> · <span className={f.basis === "description" ? "" : "font-mono"}>{f.fault}</span>
                </p>
                <p className="mt-0.5 text-xs text-ink-muted">
                  <span className="tabular-nums">{minutesText(f.downtime_minutes)}</span> over {f.stops} {f.stops === 1 ? "stop" : "stops"} · last {dayLabel(f.last_stop)}
                  {f.stops >= 2 && <> · <span className="font-medium text-ink">repeats</span></>}
                </p>
              </div>
              {f.machine_id && <ButtonLink href={`/machines/${enc(f.machine_id)}`} size="sm" variant="ghost">Machine</ButtonLink>}
            </li>
          ))}
        </ol>
      )}
      <p className="border-t border-line px-4 py-2 text-xs text-ink-faint">Rule · {rule}</p>
    </Card>
  );
}

export function FocusHomeView({ home }: { home: Home }) {
  return (
    <div className="mx-auto max-w-[1400px] space-y-4">
      <PageHeader eyebrow={`Pilot focus · ${home.line_name}`} title="Are stops getting fixed faster?"
        description="Downtime, repair time and repeat stops on this line this week, against the week before the pilot."
        actions={<>
          {!API_CONFIGURED && <Badge tone="info">Sample data</Badge>}
          <ButtonLink href={RESULTS_HREF}>Pilot results</ButtonLink>
          <ButtonLink href={lineMainHref(home.line_id)}>Line main</ButtonLink>
        </>} />
      <OneNumber home={home} />
      {home.notes.map((n) => <p key={n} role="note" className="rounded-lg border border-line bg-info-soft px-4 py-2 text-sm text-ink">{n}</p>)}
      <div className="grid gap-4 lg:grid-cols-2">
        <OpenStops stops={home.open_stops} />
        <FixFirst rows={home.fix_first} rule={home.fix_first_rule} window={home.loss_window?.label} />
      </div>
      <details className="rounded-lg border border-line bg-surface px-4 py-3 text-sm">
        <summary className="cursor-pointer font-medium text-ink">How we got these numbers</summary>
        <p className="mt-2 text-ink-muted">{home.method}</p>
        <p className="mt-2 text-xs text-ink-faint">Rule · fixed calculation from the plant&apos;s own work orders. No AI writes these numbers.</p>
      </details>
    </div>
  );
}

/** The focus Home for a line (default: the pilot line). Loading, error and data states. */
export function FocusHome({ lineId }: { lineId: string | null }) {
  const home = useLoad(() => getFocusHome(lineId), [lineId]);
  if (home.error != null) return <div className="mx-auto max-w-[1400px]"><ErrorNotice error={home.error} /></div>;
  if (!home.data) return <SkeletonRows rows={6} label="Loading this week on the line" />;
  return <FocusHomeView home={home.data} />;
}
