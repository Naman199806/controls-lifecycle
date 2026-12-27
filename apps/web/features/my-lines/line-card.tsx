"use client";
/** One line's card (brief 233). `readOnly` drops the actions: the plant hub (brief 234) shows it that way. */
import Link from "next/link";
import type { ReactNode } from "react";
import { MetricValue } from "@/components/metric/metric-value";
import { Badge, ButtonLink, Card } from "@/components/ui/primitives";
import { TrustBadge } from "@/features/data-quality/trust-badge";
import { goalLine } from "@/features/metric-source/reading";
import { actions, normalText, ownerText } from "./logic";
import type { LineCardData } from "./types";
import { DowntimeSource } from "@/components/metric/downtime-source";

function Figure({ label, value, hint, bad }: { label: string; value: ReactNode; hint?: ReactNode; bad?: boolean }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs font-medium text-ink-muted">{label}</dt>
      <dd className={`text-lg font-semibold tabular-nums ${bad ? "text-danger" : "text-ink"}`}>{value}</dd>
      {hint && <dd className="text-xs text-ink-muted">{hint}</dd>}
    </div>
  );
}

export function LineCard({ card, readOnly = false }: { card: LineCardData; readOnly?: boolean }) {
  const d = card.downtime, o = card.oee, loss = card.biggest_loss;
  const owner = { id: card.line_id, name: card.name };
  const href = readOnly ? `/lines/${encodeURIComponent(card.line_id)}` : `/my-lines/${encodeURIComponent(card.line_id)}`;
  return (
    <Card data-testid="line-card" aria-label={card.name}>
      <div className="flex flex-wrap items-start justify-between gap-2 border-b border-line px-4 py-3">
        <div className="min-w-0">
          <h2 className="text-base font-semibold text-ink"><Link href={href} className="underline-offset-2 hover:underline">{card.name}</Link></h2>
          <p className="text-xs text-ink-muted">{card.plant_name} · {ownerText(card)}</p>
        </div>
        <TrustBadge trust={card.trust} kpi="Data" />
      </div>
      {card.why.length > 0 && (
        <ul className="flex flex-wrap gap-1.5 px-4 pt-3" aria-label="Why it needs you">
          {card.why.map((w) => <li key={w}><Badge tone="accent">{w}</Badge></li>)}
        </ul>
      )}
      {card.connect ? (
        <div data-testid="connect" className="mx-4 mt-3 rounded-md border border-dashed border-line-strong px-3 py-3">
          <p className="text-sm text-ink">{card.connect.message}</p>
          <ButtonLink href={card.connect.href} size="sm" className="mt-2">Connect data</ButtonLink>
        </div>
      ) : (
        <dl className="grid grid-cols-2 gap-3 px-4 pt-3 lg:grid-cols-4">
          <Figure label="Downtime today" value={<MetricValue kpi="downtime_minutes" value={d?.today} owner={owner} period="today" />} hint={normalText(d?.normal_day)} bad={d?.today_over} />
          <Figure label="Downtime this week" value={<MetricValue kpi="downtime_minutes" value={d?.week} owner={owner} period="this week so far" />} hint={normalText(d?.week_normal)} bad={d?.week_over} />
          <Figure label="OEE" value={<MetricValue kpi="oee" value={o?.value} owner={owner} period="latest KPI week" />} hint={goalLine("oee", o?.goal)} bad={o?.below} />
          <Figure label="Biggest loss this week" value={loss ? loss.label : "None"}
            hint={loss ? <>{loss.machine_name && `${loss.machine_name} · `}<MetricValue kpi="downtime_minutes" value={loss.minutes} period="this week so far" /></> : undefined} />
        </dl>
      )}
      {!card.connect && d?.source && (
        <div className="px-4 pt-2">
          <DowntimeSource lineId={card.line_id} down={{ source: d.source, start: d.week_start ?? "", end: d.until ?? "",
            minutes: d.week ?? 0, stops: 0, other: d.other,
            difference_minutes: d.other && d.week != null ? d.other.minutes - d.week : null }} />
        </div>
      )}
      <dl className="grid grid-cols-2 gap-3 px-4 py-3 lg:grid-cols-4">
        <Figure label="Stops waiting for a reason" value={card.stops_waiting} />
        <Figure label="Overdue tickets" value={card.overdue_tickets.count} bad={card.overdue_tickets.count > 0} />
        <Figure label="Projects at risk" value={card.projects_at_risk.count} bad={card.projects_at_risk.count > 0} />
        <Figure label="Line book changes waiting on you" value={card.changes_waiting.count} />
      </dl>
      {!readOnly && (
        <div className="flex flex-wrap gap-2 border-t border-line px-4 py-3">
          {actions(card).map((a) => <ButtonLink key={a.label} href={a.href}>{a.label}</ButtonLink>)}
        </div>
      )}
    </Card>
  );
}
