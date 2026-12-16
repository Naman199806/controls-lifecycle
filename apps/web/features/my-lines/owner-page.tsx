"use client";
/** /my-lines/<line> (brief 233): the Owner tab. The card in full, the people, the handover and this week's verified wins. */
import Link from "next/link";
import { minutesText } from "@/features/metric-source/format";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Card, CardHeader, PageHeader } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getMyLine, MY_LINES_USES_API } from "./api";
import { LineCard } from "./line-card";
import { TIE_LABEL } from "./logic";
import type { LineItem, MyLine } from "./types";

const enc = encodeURIComponent;

function Items({ title, empty, items }: { title: string; empty: string; items: LineItem[] }) {
  return (
    <Card aria-label={title}>
      <CardHeader title={title} />
      {items.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">{empty}</p> : (
        <ul className="divide-y divide-line">
          {items.map((i) => (
            <li key={i.id} className="px-4 py-2 text-sm">
              <Link href={i.href} className="font-medium text-ink underline">{i.title}</Link>
              <p className="text-ink-muted">{i.detail}</p>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function People({ people }: { people: MyLine["people"] }) {
  return (
    <Card aria-label="People on this line">
      <CardHeader title="People on this line" />
      {people.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">Nobody is linked to this line in the org chart.</p> : (
        <ul className="divide-y divide-line">
          {people.map((p) => (
            <li key={p.user_id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2 text-sm">
              <span><span className="font-medium text-ink">{p.name}</span><span className="text-ink-muted"> · {[p.title, p.department].filter(Boolean).join(", ")}</span></span>
              <Badge tone={p.tie === "owner" ? "accent" : p.tie === "dotted" ? "info" : "neutral"}>{TIE_LABEL[p.tie]}</Badge>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function Handover({ lineId, handover }: { lineId: string; handover: MyLine["handover"] }) {
  const r = handover.report;
  return (
    <Card aria-label="Shift handover">
      <CardHeader title="Shift handover" subtitle={r ? `${r.shift_name} shift, ${r.shift_day}${r.signed_name ? `, signed by ${r.signed_name}` : ", not signed"}` : undefined}
        actions={<Link className="text-sm underline" href={`/lines/${enc(lineId)}/shift`}>Open handover</Link>} />
      <div className="space-y-2 px-4 py-3 text-sm text-ink">
        {r?.lead_notes && <p className="whitespace-pre-wrap">{r.lead_notes}</p>}
        {handover.notes.map((n, i) => <p key={`${n.at}-${i}`}><span className="text-ink-muted">{n.incident}{n.from_name ? `, ${n.from_name}` : ""}: </span>{n.text}</p>)}
        {!r?.lead_notes && handover.notes.length === 0 && <p className="text-ink-muted">No handover notes for the latest shift.</p>}
      </div>
    </Card>
  );
}

export function OwnerView({ lineId }: { lineId: string }) {
  const { data, error } = useLoad(() => getMyLine(lineId), [lineId]);
  if (error != null) return <ErrorNotice error={error} />;
  if (!data) return <SkeletonRows rows={6} label="Loading line" />;
  const { card, week } = data;
  return (
    <div className="mx-auto max-w-[1100px] space-y-4">
      <PageHeader title={card.name} description="What the line's owner has to act on."
        eyebrow={<Link href="/my-lines" className="underline">My lines</Link>}
        actions={!MY_LINES_USES_API && <Badge tone="info">Sample data</Badge>} />
      <nav aria-label="Line views" className="flex gap-4 border-b border-line text-sm">
        <span aria-current="page" className="border-b-2 border-accent pb-2 font-semibold text-ink">Owner</span>
        <Link className="pb-2 text-ink-muted hover:text-ink" href={`/lines/${enc(lineId)}`}>Line overview</Link>
        <Link className="pb-2 text-ink-muted hover:text-ink" href={`/lines/${enc(lineId)}/hub`}>Line main</Link>
      </nav>
      <LineCard card={card} />
      <p className="text-xs text-ink-muted">{data.normal_rule}</p>
      <div className="grid gap-4 lg:grid-cols-2">
        <Items title="Overdue tickets" empty="No overdue tickets." items={card.overdue_tickets.items} />
        <Items title="Projects at risk" empty="No project is at risk." items={card.projects_at_risk.items} />
        <Items title="Line book changes waiting on you" empty="Nothing is waiting on you." items={card.changes_waiting.items} />
        <Card aria-label="Verified wins this week">
          <CardHeader title="Verified wins this week" />
          {data.wins.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">No verified wins yet this week.</p> : (
            <ul className="divide-y divide-line">
              {data.wins.map((w) => (
                <li key={w.id} className="px-4 py-2 text-sm">
                  <Link href={w.href} className="font-medium text-ink underline">{w.title}</Link>
                  {w.minutes_per_day != null && <span className="text-ink-muted"> · {minutesText(w.minutes_per_day)} a day recovered</span>}
                </li>
              ))}
            </ul>
          )}
        </Card>
        <People people={data.people} />
        <Handover lineId={lineId} handover={data.handover} />
      </div>
      <p className="text-sm text-ink-muted">
        Last 7 days: <Link className="underline" href={`/lines/${enc(lineId)}/changeovers`}>{week.changeovers} changeover{week.changeovers === 1 ? "" : "s"}</Link>
        {" · "}<Link className="underline" href={`/lines/${enc(lineId)}/rounds`}>{week.rounds_late} late and {week.rounds_skipped} skipped rounds</Link>
      </p>
    </div>
  );
}
