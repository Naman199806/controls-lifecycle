"use client";
/**
 * Plant scorecard (brief 104): the manager's home. One card per line (OEE today and its 30-day trend, downtime
 * hours and cost this week, top loss, open incidents, shift), lines sorted by downtime cost, and a red banner for
 * any line with abnormal downtime (rule stated on the page). KPIs and the story behind them; no device detail.
 */
import Link from "next/link";
import { useState } from "react";
import { Explain } from "@/components/ui/explain";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, PageHeader, cx } from "@/components/ui/primitives";
import { formatPct } from "@/features/kpis/logic";
import { PageSkeleton } from "@/components/ui/skeleton";
import { NextStep } from "@/features/empty-states";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import { loadScorecard } from "./load";
import { ABNORMAL_RULE, age, filterCards, LINE_FILTER_KEY, money, parseLineFilter, type LineCard, type LineFilter } from "./scorecard";

const enc = encodeURIComponent;

export function Sparkline({ values, label }: { values: (number | null)[]; label: string }) {
  const pts = values.map((v, i) => [i, v] as const).filter((p): p is readonly [number, number] => p[1] != null);
  if (pts.length < 2) return <div className="h-8 text-xs text-ink-faint">No trend yet</div>;
  const W = 120, H = 32;
  const lo = Math.min(...pts.map((p) => p[1])), hi = Math.max(...pts.map((p) => p[1]));
  const x = (i: number) => (i / Math.max(1, values.length - 1)) * W;
  const y = (v: number) => (hi === lo ? H / 2 : H - 2 - ((v - lo) / (hi - lo)) * (H - 4));
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="h-8 w-[120px]" role="img" aria-label={label}>
      <polyline fill="none" stroke="currentColor" strokeWidth={1.5} className="text-accent" points={pts.map(([i, v]) => `${x(i)},${y(v)}`).join(" ")} />
    </svg>
  );
}

function Card({ c }: { c: LineCard }) {
  const flagged = c.abnormal?.abnormal;
  return (
    <Link href={`/lines/${enc(c.lineId)}/story`} data-line-card={c.lineId}
      className={cx("block rounded-lg border bg-surface p-4 shadow-card hover:border-line-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
        flagged ? "border-danger" : "border-line")}>
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h2 className="truncate text-base font-semibold text-ink">{c.lineName}</h2>
          {c.plantName && <p className="truncate text-xs text-ink-muted">{c.plantName}</p>}
        </div>
        {flagged ? <Badge tone="danger">Abnormal downtime</Badge> : c.shift ? <Badge>{c.shift}</Badge> : null}
      </div>
      {!c.hasData ? (
        <p className="mt-4 text-sm text-ink-muted">No KPI data yet: import the line&apos;s MES exports.</p>
      ) : (
        <>
          <div className="mt-3 flex items-end justify-between gap-3">
            <div>
              <div className="text-xs text-ink-muted"><span onClick={(e) => e.preventDefault()}><Explain term="oee" /></span> today</div>
              <div className="text-2xl font-semibold tabular-nums text-ink">{formatPct(c.oeeToday)}</div>
            </div>
            <Sparkline values={c.oeeTrend} label={`OEE over the last ${c.oeeTrend.length} days`} />
          </div>
          <dl className="mt-3 grid grid-cols-2 gap-x-3 gap-y-2 text-sm">
            <div><dt className="text-xs text-ink-muted">Downtime this week</dt><dd className="tabular-nums text-ink">{c.downtimeHoursWeek} h</dd></div>
            <div><dt className="text-xs text-ink-muted">Cost this week</dt>
              <dd className="tabular-nums text-ink" title={c.costWeek.cost != null && c.costWeek.costedMinutes < c.costWeek.totalMinutes ? "Some machines have no downtime cost per hour set" : undefined}>
                {money(c.costWeek.cost)}{c.costWeek.cost != null && c.costWeek.costedMinutes < c.costWeek.totalMinutes ? "*" : ""}
              </dd></div>
            <div className="col-span-2"><dt className="text-xs text-ink-muted">Top loss</dt><dd className="truncate text-ink">{c.topLoss ? `${c.topLoss.label} · ${c.topLoss.minutes} min` : "No downtime recorded"}</dd></div>
          </dl>
        </>
      )}
      <div className="mt-3 flex items-center justify-between border-t border-line pt-2 text-xs text-ink-muted">
        <span>{c.openIncidents} open incident{c.openIncidents === 1 ? "" : "s"}{c.oldestIncidentAt ? ` · oldest ${age(c.oldestIncidentAt)}` : ""}</span>
        <span className="text-accent-strong">Line story →</span>
      </div>
    </Link>
  );
}

/** Managers choose lines too (brief 104 addendum): all lines, or a remembered pick. */
function LineFilterControl({ cards, filter, onChange }: { cards: LineCard[]; filter: LineFilter; onChange: (f: LineFilter) => void }) {
  const picked = new Set(filter.mode === "pick" ? filter.ids : []);
  const toggle = (id: string) => {
    const n = new Set(picked); if (n.has(id)) n.delete(id); else n.add(id);
    onChange(n.size ? { mode: "pick", ids: [...n] } : { mode: "all" });
  };
  return (
    <details className="group relative">
      <summary className="flex h-10 cursor-pointer list-none items-center gap-2 rounded-md border border-line bg-surface px-3 text-sm text-ink hover:border-line-strong">
        Lines: <span className="font-medium">{filter.mode === "all" ? "All lines" : `${filter.ids.length} chosen`}</span>
      </summary>
      <div className="absolute right-0 z-20 mt-1 w-72 rounded-lg border border-line bg-surface p-2 shadow-pop" role="group" aria-label="Choose lines">
        <label className="flex min-h-10 items-center gap-2 rounded px-2 text-sm hover:bg-surface-sunken">
          <input type="radio" name="line-filter" checked={filter.mode === "all"} onChange={() => onChange({ mode: "all" })} /> All lines
        </label>
        <div className="my-1 border-t border-line" />
        {cards.map((c) => (
          <label key={c.lineId} className="flex min-h-10 items-center gap-2 rounded px-2 text-sm hover:bg-surface-sunken">
            <input type="checkbox" checked={picked.has(c.lineId)} onChange={() => toggle(c.lineId)} />
            <span className="truncate">{c.lineName}</span>
          </label>
        ))}
      </div>
    </details>
  );
}

function useLineFilter(): [LineFilter, (f: LineFilter) => void] {
  // Read once on mount. The cards (and this control) only render after data loads, so no hydration mismatch.
  const [f, setF] = useState<LineFilter>(() => {
    try { return typeof window === "undefined" ? { mode: "all" } : parseLineFilter(window.localStorage.getItem(LINE_FILTER_KEY)); }
    catch { return { mode: "all" }; }
  });
  const set = (next: LineFilter) => {
    setF(next);
    try { window.localStorage.setItem(LINE_FILTER_KEY, JSON.stringify(next)); } catch { /* storage blocked */ }
  };
  return [f, set];
}

export function PlantScorecard() {
  const data = useLoad(() => loadScorecard(), []);
  const [filter, setFilter] = useLineFilter();
  const shown = data.data ? filterCards(data.data, filter) : null;
  const flagged = (shown ?? []).filter((c) => c.abnormal?.abnormal);
  return (
    <div className="mx-auto max-w-[1400px] space-y-5">
      <PageHeader title="Plant scorecard" description="Every line at a glance, most expensive downtime first. Open a line for the story behind the numbers."
        actions={<>
          {data.data && data.data.length > 1 && <LineFilterControl cards={data.data} filter={filter} onChange={setFilter} />}
          {!API_CONFIGURED && <Badge tone="info">Sample data</Badge>}
        </>} />
      {flagged.length > 0 && (
        <div role="alert" className="rounded-lg border border-danger bg-danger-soft px-4 py-3 text-sm text-ink">
          <p className="font-semibold text-danger">Abnormal downtime today on {flagged.map((c) => c.lineName).join(", ")}</p>
          <ul className="mt-1 space-y-0.5">
            {flagged.map((c) => (
              <li key={c.lineId}>
                <Link className="underline" href={`/lines/${enc(c.lineId)}/story`}>{c.lineName}</Link>: {Math.round(c.abnormal!.todayMinutes)} min today vs a median of {Math.round(c.abnormal!.medianMinutes ?? 0)} min/day.
              </li>
            ))}
          </ul>
          <p className="mt-1 text-xs text-ink-muted">{ABNORMAL_RULE}</p>
        </div>
      )}
      {data.error != null ? <ErrorNotice error={data.error} />
        : !shown ? <PageSkeleton shape="cards" label="Loading the plant scorecard" />
        : shown.length === 0 ? <NextStep step="connectLine" title="No lines yet" why="The scorecard shows where each line loses time and money, so it needs a plant with its lines." />
        : (
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {shown.map((c) => <Card key={c.lineId} c={c} />)}
          </div>
        )}
      <p className="text-xs text-ink-faint">OEE and downtime from the lines&apos; MES exports (rules.kpi). Cost = stop minutes × each machine&apos;s downtime cost per hour; * means some machines have no rate set. {ABNORMAL_RULE}</p>
    </div>
  );
}
