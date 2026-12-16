"use client";
/** /me: what needs me today, my KPIs against goals, my last verified wins, my 1:1 notes and setup steps left. One
 *  column on a phone. Only my own data. */
import Link from "next/link";
import type { ReactNode } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Card, CardHeader, PageHeader } from "@/components/ui/primitives";
import { PageSkeleton } from "@/components/ui/skeleton";
import { NextStep } from "@/features/empty-states";
import { useLoad } from "@/features/plants/use-load";
import { getSummary, ME_USES_API, type Summary } from "./api";
import { goalLabel, goalTone, kpiText, tabHref } from "./logic";

const LINK = "inline-flex min-h-11 items-center text-sm underline";
const day = (iso: string) => new Date(iso).toLocaleDateString(undefined, { timeZone: "UTC" });

function Box({ title, id, children }: { title: string; id: string; children: ReactNode }) {
  return (
    <Card data-testid={id} aria-label={title}>
      <CardHeader title={title} />
      <div className="px-4 py-3 text-sm">{children}</div>
    </Card>
  );
}

function Today({ rows }: { rows: Summary["today"] }) {
  const due = rows.filter((r) => r.count > 0);
  return (
    <Box title="What needs me today" id="me-today">
      {due.length === 0 ? <p className="text-ink-muted">Nothing is waiting on you.</p> : (
        <ul className="divide-y divide-line">
          {due.map((r) => (
            <li key={r.key}>
              <Link href={r.href} className="flex min-h-11 items-center justify-between gap-3 text-ink hover:underline">
                <span>{r.label}</span><Badge tone="accent">{r.count}</Badge>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Box>
  );
}

function Kpis({ kpis }: { kpis: Summary["kpis"] }) {
  return (
    <section aria-label="My KPIs" data-testid="me-kpis">
      <h2 className="mb-2 text-sm font-semibold text-ink">My KPIs against goals</h2>
      {kpis.length === 0 ? <NextStep step="setGoal" title="No KPI is yours yet" why="KPIs follow the lines, machines and department you own. A goal shows whether your work is moving them." /> : (
        <ul className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {kpis.map((k) => (
            <li key={k.key} data-testid="me-kpi" className="rounded-lg border border-line bg-surface p-3 text-sm shadow-card">
              <p className="text-ink-muted">{k.name}</p>
              <p className="text-xl font-semibold tabular-nums text-ink">{kpiText(k.value, k.unit)}</p>
              <p className="text-xs text-ink-muted">{k.target === null ? "No goal set" : `Goal ${kpiText(k.target, k.unit)}`}</p>
              {k.goal_status && <Badge tone={goalTone(k.goal_status)}>{goalLabel(k.goal_status)}</Badge>}
              {k.value === null && k.feed_hint && <p className="text-xs text-ink-faint">{k.feed_hint}</p>}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function Overview() {
  const { data: d, error } = useLoad(getSummary, []);
  return (
    <div className="mx-auto max-w-[1100px] space-y-4" data-testid="me-overview">
      <PageHeader title="Me" description="Your day, your numbers and your work. Only your own data."
        actions={!ME_USES_API ? <Badge tone="info">Sample data</Badge> : undefined} />
      {error != null && <ErrorNotice error={error} />}
      {!d && error == null && <PageSkeleton shape="tiles" label="Loading your overview" />}
      {d && (
        <>
          <Today rows={d.today} />
          <Kpis kpis={d.kpis} />
          <div className="grid gap-4 md:grid-cols-3">
            <Box title="Last verified wins" id="me-wins">
              {d.wins.off ? <p className="text-ink-muted">The contribution record is turned off for this company.</p>
                : d.wins.items.length === 0 ? <p className="text-ink-muted">No verified win yet.</p> : (
                  <ul className="space-y-1">
                    {d.wins.items.map((w) => (
                      <li key={w.href}><Link href={w.href} className="underline">{w.title}</Link>
                        <span className="text-ink-muted"> · {day(w.on)} · {w.minutes_per_month} min a month</span></li>
                    ))}
                  </ul>
                )}
            </Box>
            <Box title="My next 1:1" id="me-one-on-one">
              {!d.one_on_one ? <p className="text-ink-muted">No manager is set for you in the org chart.</p> : (
                <>
                  <p className="text-ink">With {d.one_on_one.manager}</p>
                  <p className="text-xs text-ink-muted">{d.one_on_one.last_met_at ? `Last met ${day(d.one_on_one.last_met_at)}.` : "Not met yet."} No date is scheduled here.</p>
                  <p className="mt-2 whitespace-pre-wrap text-ink">{d.one_on_one.notes || "No shared notes yet."}</p>
                </>
              )}
            </Box>
            <Box title="Setup steps left" id="me-setup">
              {d.setup.length === 0 ? <p className="text-ink-muted">Setup is done.</p> : (
                <>
                  <ul className="list-disc pl-5 text-ink">{d.setup.map((s) => <li key={s.key}>{s.label}</li>)}</ul>
                  <Link href={tabHref("setup")} className={LINK}>Finish setup</Link>
                </>
              )}
            </Box>
          </div>
        </>
      )}
    </div>
  );
}
