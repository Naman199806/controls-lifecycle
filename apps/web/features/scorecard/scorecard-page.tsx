"use client";
/** /me/scorecard (brief 225): my goals, KPIs, projects, overdue tickets and what changed since last week.
 *  Built for a phone. It is about my own work: nobody is ranked against anybody. */
import Link from "next/link";
import { useState } from "react";
import { MetricValue } from "@/components/metric/metric-value";
import { Dialog } from "@/components/ui/dialog";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, PageHeader } from "@/components/ui/primitives";
import { Loading } from "@/components/ui/states";
import { getGoal, getMeta, getScorecard } from "@/features/goals/api";
import { CheckInForm } from "@/features/goals/check-in-form";
import { GoalPanel, StatusBadge } from "@/features/goals/goal-panel";
import { targetLine, trendLine } from "@/features/goals/logic";
import type { Goal } from "@/features/goals/types";
import { useLoad } from "@/features/plants/use-load";

function CheckIn({ id, onDone }: { id: string; onDone: () => void }) {
  const d = useLoad(() => getGoal(id), [id]);
  if (d.error) return <ErrorNotice error={d.error} />;
  return d.data ? <CheckInForm goalId={id} prefill={d.data.prefill} onSaved={onDone} /> : <Loading />;
}

function Section({ title, empty, children }: { title: string; empty: string; children: React.ReactNode[] }) {
  return (
    <Card aria-label={title}>
      <CardHeader title={title} />
      {children.length ? <ul className="divide-y divide-line">{children}</ul> : <p className="px-4 py-3 text-sm text-ink-muted">{empty}</p>}
    </Card>
  );
}

const label = (key: string) => key.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

export function ScorecardPage() {
  const card = useLoad(getScorecard, []);
  const meta = useLoad(getMeta, []);
  const meId = meta.data?.me;
  const [checking, setChecking] = useState<Goal | null>(null);
  const [open, setOpen] = useState<Goal | null>(null);
  const [saved, setSaved] = useState("");
  const d = card.data;
  return (
    <>
      <PageHeader title="My scorecard" description="Your goals and work, and what changed since last week."
        actions={<><Link href="/goals" className="text-sm underline">All goals</Link>
          {meId && <Link href={`/people/${encodeURIComponent(meId)}`} className="text-sm underline">My contribution record</Link>}</>} />
      {card.error != null && <ErrorNotice error={card.error} />}
      {!d && !card.error && <Loading />}
      {saved && <p role="status" className="mb-3 rounded-md bg-success-soft px-3 py-2 text-sm text-success">{saved}</p>}
      {d && (
        <div className="mx-auto max-w-2xl space-y-4">
          {d.to_answer.length > 0 && (
            <Section title="Waiting for your answer" empty="">
              {d.to_answer.map((g) => (
                <li key={g.id} className="flex items-center justify-between gap-3 px-4 py-3 text-sm">
                  <span className="min-w-0 text-ink">{g.owner_name}: {g.title}</span>
                  <Button onClick={() => setOpen(g)}>Review</Button>
                </li>
              ))}
            </Section>
          )}
          <Section title="My goals" empty="No goals yet. Propose one from All goals.">
            {d.goals.map((g) => (
              <li key={g.id} className="space-y-1 px-4 py-3 text-sm">
                <p className="flex flex-wrap items-center gap-2"><StatusBadge goal={g} /><span className="font-medium text-ink">{g.title}</span></p>
                <p className="text-ink-muted">{targetLine(g)}. {trendLine(g)}.</p>
                <div className="flex gap-2 pt-1">
                  {g.can_check_in && <Button variant="primary" onClick={() => { setSaved(""); setChecking(g); }}>Check in</Button>}
                  <Button onClick={() => setOpen(g)}>Details</Button>
                </div>
              </li>
            ))}
          </Section>
          <Section title="Since last week" empty="Nothing changed.">
            {d.changes.map((c, i) => <li key={i} className="px-4 py-2 text-sm"><span className="text-xs text-ink-muted">{c.on}</span><p className="text-ink">{c.text}</p></li>)}
          </Section>
          <Section title="Overdue tickets" empty="Nothing overdue.">
            {d.overdue_tickets.map((t) => (
              <li key={t.id} className="px-4 py-3 text-sm">
                <Link href={`/tickets/${t.id}`} className="text-ink underline">#{t.number} {t.title}</Link>
                <p className="text-xs text-ink-muted">Due {t.due_on}</p>
              </li>
            ))}
          </Section>
          <Section title="My KPIs" empty="No KPIs are assigned to you yet.">
            {d.kpis.map((k, i) => (
              <li key={`${k.kpi_key}-${i}`} className="flex items-center justify-between gap-3 px-4 py-3 text-sm">
                <span className="text-ink">{label(k.kpi_key)}</span>
                <span className="text-right text-ink-muted"><MetricValue kpi={k.kpi_key} value={k.value} hint={k.feed_hint ?? undefined} />{k.value == null && k.feed_hint ? `: ${k.feed_hint}` : ""}</span>
              </li>
            ))}
          </Section>
          <Section title="My projects" empty="No open projects.">
            {d.projects.map((p) => (
              <li key={p.id} className="px-4 py-3 text-sm">
                <Link href={`/projects/${p.id}`} className="text-ink underline">{p.title}</Link>
                <p className="text-xs text-ink-muted">{label(p.status)}{p.due_date ? ` · due ${p.due_date}` : ""}</p>
              </li>
            ))}
          </Section>
        </div>
      )}
      <Dialog open={checking !== null} onOpenChange={(o) => { if (!o) setChecking(null); }} title={checking?.title ?? "Check in"} sheet>
        {checking && <CheckIn id={checking.id} onDone={() => { setChecking(null); setSaved("Check-in saved."); card.reload(); }} />}
      </Dialog>
      {meta.data && <GoalPanel goal={open} meta={meta.data} onClose={() => setOpen(null)} onChanged={card.reload} />}
    </>
  );
}
