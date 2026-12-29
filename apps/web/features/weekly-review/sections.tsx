"use client";
/** The sections of the weekly review. The page shows them all in a column; meeting mode shows one per screen.
 *  Every figure names its source and links to the rows behind it. Nothing here decides anything: the API sends the numbers. */
import dynamic from "next/dynamic";
import Link from "next/link";
import { Badge } from "@/components/ui/primitives";
import { NotReadNotice } from "@/features/kpis/gap-notice";
import { MetricValue } from "@/components/metric/metric-value";
import { fromRatio, minutesText, ratioText, signedMetric } from "@/features/metric-source/format";
import { barWidths, changedLabel, changedValue, compareText, points, tone } from "./logic";
import { HBar } from "@/components/charts";
import type { Review, SourceLink } from "./types";
import { DowntimeSource } from "@/components/metric/downtime-source";

const SourceNote = dynamic(() => import("@/features/data-source/source-note"), { loading: () => null });   // brief 373: its own fallback, or the page blanks while it loads

const TONE_CLASS = { success: "text-success", danger: "text-danger", neutral: "text-ink-muted" } as const;

export function Source({ s }: { s: SourceLink }) {
  return (
    <Link href={s.href} className="text-xs text-accent-strong underline-offset-2 hover:underline print:no-underline">
      {s.label} ({s.rows.toLocaleString("en-US")} {s.rows === 1 ? "row" : "rows"})
    </Link>
  );
}

export function TrustNotice({ r }: { r: Review }) {
  const t = r.report.trust;
  return (
    <div data-testid="trust" data-state={t.state} className={`rounded-md border px-3 py-2 text-sm ${t.state === "trusted" ? "border-line bg-surface-sunken text-ink-muted" : "border-danger/40 bg-danger-soft text-ink"}`}>
      {t.state === "trusted" ? <p>Every weekday has data{t.coverage.state === "ok" ? ` and ${ratioText(t.coverage.value)} of stop minutes have a reason` : ""}.</p> : (
        <>
          <p className="font-medium">Not yet trusted: read these numbers with care.</p>
          <ul className="mt-1 list-disc pl-5">{t.reasons.map((x) => <li key={x}>{x}</li>)}</ul>
        </>
      )}
      <p className="mt-1 text-xs text-ink-muted">
        Reason coverage: {t.coverage.state === "coming_soon" ? "coming soon (not measured yet)" : ratioText(t.coverage.value)} · Data trust badges: {t.badges.state === "coming_soon" ? "coming soon" : t.badges.items.map((b) => b.label).join(", ") || "none"}
      </p>
    </div>
  );
}

export function ChangedCard({ r }: { r: Review }) {
  if (r.changed.length === 0) return null;
  return (
    <div data-testid="changed" className="rounded-md border border-accent-strong/40 bg-accent-soft px-3 py-2 text-sm text-ink">
      <p className="font-medium">Changed since the snapshot ({r.frozen_at?.slice(0, 10)})</p>
      <p className="text-xs text-ink-muted">This page shows the frozen numbers. A late import or a correction moved these:</p>
      <ul className="mt-1 space-y-0.5">
        {r.changed.map((c) => (
          <li key={c.key} className="tabular-nums">{changedLabel(c.key)}: <span className="text-ink-muted">{changedValue(c.key, c.was ?? null)}</span> → <span className="font-medium">{changedValue(c.key, c.now ?? null)}</span></li>
        ))}
      </ul>
    </div>
  );
}

export function SummarySection({ r }: { r: Review }) {
  const rep = r.report;
  return (
    <div className="space-y-3">
      <NotReadNotice value={rep.not_read} />
      <SourceNote lineId={r.line_id} from={rep.week.start} to={rep.week.end} />
      <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4" aria-label="KPIs">
        {rep.kpis.map((k) => (
          <li key={k.key} data-kpi={k.key} className="rounded-lg border border-line bg-surface p-3">
            <p className="text-xs font-medium text-ink-muted">{k.label} <span className="font-normal ">({k.unit})</span></p>
            <p className="mt-1 text-3xl font-semibold tabular-nums text-ink"><MetricValue kpi={k.key} value={fromRatio(k.value)} owner={{ id: r.line_id, name: rep.line_name }} period={rep.week.label} /></p>
            <p className={`mt-1 text-xs tabular-nums ${TONE_CLASS[tone(k.vs_last_points)]}`}>{k.vs_last_points == null ? "no last week" : `${points(k.vs_last_points)} vs last week`}</p>
            <p className="text-xs tabular-nums text-ink-muted">{compareText(k)}</p>
            <p className="mt-1 text-xs text-ink-faint">{k.reference}</p>
            <Source s={k.source} />
          </li>
        ))}
      </ul>
      {!rep.has_counts && <p className="text-sm text-ink-muted">No production counts were imported for this week, so there are no KPIs to show.</p>}
      {rep.downtime ? (
        <>
          <p className="text-sm text-ink-muted">Downtime: <MetricValue kpi="downtime_minutes" value={rep.downtime_minutes} owner={{ id: r.line_id, name: rep.line_name }} period={rep.week.label} className="font-medium tabular-nums text-ink" /> in {rep.stops} stops. Time with a machine stopped: {minutesText(rep.unplanned_minutes)}. Weeks run Monday to Monday in plant time ({rep.week.tz}).</p>
          <DowntimeSource down={rep.downtime} lineId={r.line_id} sourceLine={null} />
        </>
      ) : (
        <p className="text-sm text-ink-muted">Unplanned downtime: <MetricValue kpi="downtime_minutes" value={rep.unplanned_minutes} owner={{ id: r.line_id, name: rep.line_name }} period={rep.week.label} className="font-medium tabular-nums text-ink" /> in {rep.stops} stops. Stops at the same time count once. Weeks run Monday to Monday in plant time ({rep.week.tz}).</p>
      )}
    </div>
  );
}

export function LossesSection({ r }: { r: Review }) {
  const { items, total_minutes, others_minutes } = r.report.losses;
  const widths = barWidths(items);
  if (items.length === 0) return <p className="text-sm text-ink-muted">No unplanned stops in this week.</p>;
  return (
    <div className="space-y-2">
      <ol className="space-y-2" aria-label="Top losses">
        {items.map((it, i) => (
          <li key={it.key} data-loss={it.key} className="space-y-1">
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 text-sm">
              <span className="font-medium text-ink">{it.rank}. {it.label} {it.no_reason && <Badge tone="danger">No reason</Badge>}</span>
              <span className="tabular-nums text-ink">{minutesText(it.minutes)} <span className="text-ink-muted">· {it.stops} stops · {ratioText(it.share)}</span></span>
            </div>
            <HBar value={widths[i]} max={100} height="h-2.5" />
            <p className="text-xs text-ink-muted">{it.rows.length > 0 ? `${it.rows.join(", ")}${it.rows_total > it.rows.length ? ` and ${it.rows_total - it.rows.length} more` : ""} · ` : ""}<Source s={it.source} /></p>
          </li>
        ))}
      </ol>
      <p className="text-xs text-ink-muted">Top {items.length} of {minutesText(total_minutes)} unplanned{others_minutes > 0 ? `; ${minutesText(others_minutes)} in other reasons` : ""}. {r.report.losses.reference}.</p>
    </div>
  );
}

export function FixesSection({ r }: { r: Review }) {
  const f = r.report.fixes;
  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-2">
        <p className="rounded-lg border border-line bg-surface p-3"><span className="block text-xs font-medium text-ink-muted">Minutes recovered this week</span><span data-testid="recovered-week" className="text-3xl font-semibold tabular-nums text-ink">{signedMetric(f.week_minutes, "min")}</span></p>
        <p className="rounded-lg border border-line bg-surface p-3"><span className="block text-xs font-medium text-ink-muted">Month to date</span><span data-testid="recovered-month" className="text-3xl font-semibold tabular-nums text-ink">{signedMetric(f.month_minutes, "min")}</span></p>
      </div>
      {f.items.length === 0 ? <p className="text-sm text-ink-muted">No verified fixes counted this week.</p> : (
        <ul className="divide-y divide-line rounded-md border border-line" aria-label="Verified fixes">
          {f.items.map((x) => (
            <li key={x.ticket_id} className="space-y-0.5 px-3 py-2 text-sm">
              <p className="flex flex-wrap items-baseline justify-between gap-2"><span className="font-medium text-ink"><Link href={`/tickets/${encodeURIComponent(x.ticket_id)}`} className="underline-offset-2 hover:underline">{x.number}</Link> {x.title}</span><span className="tabular-nums text-ink">{signedMetric(x.week_minutes, "min")} this week</span></p>
              <p className="text-xs text-ink-muted">{x.no_baseline ? `No stops of ${x.fault} in the 14 days before the fix, so nothing to compare.` : `${x.fault}: ${x.before_stops} stops (${minutesText(x.before_minutes)}) in the 14 days before, ${x.after_stops} (${minutesText(x.after_minutes)}) in the ${x.elapsed_days} days since.`} <Source s={x.source} /></p>
            </li>
          ))}
        </ul>
      )}
      <p className="text-xs text-ink-muted">{f.reference} A repeat of the fault can make a week negative: that is shown, not hidden. <Source s={f.source} /></p>
    </div>
  );
}

export function TicketsSection({ r }: { r: Review }) {
  const t = r.report.tickets;
  if (t.teams.length === 0) return <p className="text-sm text-ink-muted">No tickets opened, closed or overdue on this line. <Source s={t.source} /></p>;
  return (
    <div className="space-y-2">
      <table className="w-full text-sm" aria-label="Tickets by team">
        <thead><tr className="text-left text-xs text-ink-muted"><th className="py-1 pr-3 font-medium">Team</th><th className="px-3 text-right font-medium">Opened</th><th className="px-3 text-right font-medium">Closed</th><th className="pl-3 text-right font-medium">Overdue</th></tr></thead>
        <tbody>
          {t.teams.map((x) => (
            <tr key={x.team} data-team={x.team} className="border-t border-line tabular-nums"><td className="py-1.5 pr-3 text-ink">{x.team}</td><td className="px-3 text-right">{x.opened}</td><td className="px-3 text-right">{x.closed}</td><td className={`pl-3 text-right ${x.overdue > 0 ? "font-semibold text-danger" : ""}`}>{x.overdue}</td></tr>
          ))}
        </tbody>
      </table>
      <p className="text-xs text-ink-muted">Opened and closed in this week; overdue = still open past the due date. Restricted tickets are left out. <Source s={t.source} /></p>
    </div>
  );
}

export function ProjectsSection({ r }: { r: Review }) {
  const p = r.report.projects;
  if (p.at_risk.length === 0) return <p className="text-sm text-ink-muted">No projects at risk: none past their due date, none due within 14 days without an update. <Source s={p.source} /></p>;
  return (
    <div className="space-y-2">
      <ul className="divide-y divide-line rounded-md border border-line" aria-label="Projects at risk">
        {p.at_risk.map((x) => (
          <li key={x.id} className="px-3 py-2 text-sm"><p className="font-medium text-ink"><Link href={`/lines/${encodeURIComponent(r.line_id)}/projects/${encodeURIComponent(x.id)}`} className="underline-offset-2 hover:underline">{x.title}</Link> <span className="font-normal text-ink-muted">· {x.owner}</span></p><p className="text-xs text-danger">{x.reason}</p></li>
        ))}
      </ul>
      <p className="text-xs text-ink-muted"><Source s={p.source} /></p>
    </div>
  );
}

export function BookSection({ r }: { r: Review }) {
  const b = r.report.book;
  if (b.changes.length === 0) return <p className="text-sm text-ink-muted">No line book changes were published this week. <Source s={b.source} /></p>;
  return (
    <div className="space-y-2">
      <ul className="divide-y divide-line rounded-md border border-line" aria-label="Line book changes published">
        {b.changes.map((c) => (
          <li key={c.id} className="flex flex-wrap items-baseline justify-between gap-2 px-3 py-2 text-sm"><span><span className="font-mono text-xs text-ink-muted">{c.ref}</span> <Link href={`/lines/${encodeURIComponent(r.line_id)}/changes/${encodeURIComponent(c.id)}`} className="font-medium text-ink underline-offset-2 hover:underline">{c.title}</Link></span><span className="text-xs text-ink-muted">{c.published_at.slice(0, 10)}</span></li>
        ))}
      </ul>
      <p className="text-xs text-ink-muted"><Source s={b.source} /></p>
    </div>
  );
}
