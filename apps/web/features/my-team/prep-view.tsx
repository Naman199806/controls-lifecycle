"use client";
/** /team/{person}: 1:1 prep. Goals, check-ins, wins, stuck items, what changed since the last 1:1 and the shared notes. */
import { MetricCard } from "@/components/metric/metric-card";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, PageHeader, Stat } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { useTenant } from "@/features/tenants/tenant-provider";
import { money } from "@/features/projects/logic";
import { getPrep, markMet, saveNotes, TEAM_USES_API } from "./api";
import { Health, projectHref } from "./bits";
import { dateText } from "./logic";
import { NotesBox } from "./notes-box";

const none = (text: string) => <p className="px-4 py-3 text-sm text-ink-muted">{text}</p>;

/** Brief 392: nobody has a 1:1 with themselves, so my own address here is my own page, and nothing is asked. */
export function PrepView({ personId }: { personId: string }) {
  const { userId, known } = useTenant();
  const router = useRouter();
  const own = TEAM_USES_API && userId === personId;
  useEffect(() => { if (own) router.replace("/me"); }, [own, router]);
  if (own || (TEAM_USES_API && !known)) return <SkeletonRows rows={6} label="Loading 1:1 prep" />;
  return <Prep key={personId} personId={personId} />;
}

function Prep({ personId }: { personId: string }) {
  const { data, error, reload } = useLoad(() => getPrep(personId), [personId]);
  const [failed, setFailed] = useState<unknown>(null);
  if (error != null) return <ErrorNotice error={error} />;
  if (!data) return <SkeletonRows rows={6} label="Loading 1:1 prep" />;
  async function met() {
    setFailed(null);
    try { await markMet(personId); reload(); } catch (e) { setFailed(e); }
  }
  return (
    <div className="mx-auto max-w-[900px] space-y-4">
      <Breadcrumbs items={[{ label: "My team", href: "/team" }, { label: data.name }]} />
      <PageHeader eyebrow={[data.title, data.department].filter(Boolean).join(" · ")} title={`1:1 with ${data.name}`}
        description={`Changes since ${data.since}.`}
        actions={<>{!TEAM_USES_API && <Badge tone="info">Sample data</Badge>}<Button onClick={met}>We met: start from today</Button></>} />
      {failed != null && <ErrorNotice error={failed} />}
      <Card data-testid="prep-notes">
        <CardHeader title="Shared notes" subtitle={`You and ${data.name} both see and edit these.`} />
        <div className="px-4 py-3"><NotesBox label="Notes" initial={data.shared} save={(t, at) => saveNotes(personId, t, at)} /></div>
      </Card>
      <Card data-testid="prep-stuck">
        <CardHeader title="Stuck" />
        {data.stuck.length === 0 ? none("Nothing is stuck.") : (
          <ul className="divide-y divide-line">{data.stuck.map((s) => <li key={s.reason} className="px-4 py-2 text-sm"><Link className="underline" href={s.href}>{s.reason}</Link></li>)}</ul>
        )}
      </Card>
      <Card data-testid="prep-goals" id="goals">
        <CardHeader title="Goals and check-ins" />
        {data.goals.length === 0 ? none("No goals yet.") : (
          <ul className="divide-y divide-line">
            {data.goals.map((g) => (
              <li key={g.id} className="px-4 py-2 text-sm">
                <p className="font-medium text-ink">{g.title} {g.status === "proposed" ? <Badge>Proposed</Badge> : <Health health={g.status} />}
                  <span className="font-normal text-ink-muted"> · due {dateText(g.due)}</span></p>
                <ul className="mt-1 list-disc pl-5 text-ink-muted">{g.checkins.map((c, i) => <li key={i}>{dateText(c.on)}: {c.status.replace("_", " ")}. {c.note}</li>)}</ul>
              </li>
            ))}
          </ul>
        )}
      </Card>
      <section data-testid="prep-wins" aria-label="Wins" className="space-y-2">
        <h2 className="text-sm font-semibold text-ink">Wins</h2>
        <div className="grid gap-3 sm:grid-cols-3">
          <MetricCard kpi="recovered_minutes" label="Verified minutes a day" value={data.wins.minutes_per_day} />
          <Stat label="Savings a year" value={money(data.wins.value_per_year)} />
          <Stat label="Tickets verified" value={data.wins.verified_tickets.length} />
        </div>
        <ul className="list-disc pl-5 text-sm">
          {data.wins.projects.map((p) => <li key={p.id}><Link className="underline" href={projectHref(p.id)}>{p.title}</Link></li>)}
          {data.wins.verified_tickets.map((t) => <li key={t.id}><Link className="underline" href={`/tickets/${encodeURIComponent(t.id)}`}>{t.title}</Link></li>)}
        </ul>
      </section>
      <Card data-testid="prep-changes">
        <CardHeader title={`What changed since ${data.since}`} />
        {data.changes.length === 0 ? none("Nothing changed.") : (
          <ul className="divide-y divide-line">{data.changes.map((c, i) => <li key={i} className="px-4 py-2 text-sm"><span className="text-ink-muted">{dateText(c.on)} </span><Link className="underline" href={c.href}>{c.text}</Link></li>)}</ul>
        )}
      </Card>
    </div>
  );
}
