"use client";
/** /people/{id}/one-pager: one page for a period, to read, print or export. */
import Link from "next/link";
import { useState } from "react";
import { costText, minutesText } from "@/features/metric-source/format";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, ButtonLink, PageHeader } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { CONTRIBUTION_USES_API, downloadOnePager, getRecord, getSettings } from "./api";
import { Footer, PeriodSelect, recordHref, TurnedOff } from "./bits";
import { Bars, Trend } from "./charts";

export function OnePagerView({ personId, period, onPeriod }: { personId: string; period: string; onPeriod: (p: string) => void }) {
  const settings = useLoad(getSettings, []);
  const off = settings.data?.mode === "off";
  const { data, error } = useLoad(() => (settings.data && !off ? getRecord(personId, period, "one_pager") : Promise.resolve(null)), [personId, period, settings.data?.mode]);
  const [failed, setFailed] = useState<unknown>(null);
  if (settings.error != null) return <ErrorNotice error={settings.error} />;
  if (off) return <div className="mx-auto max-w-[900px] space-y-4"><PageHeader title="One-pager" /><TurnedOff /><Footer /></div>;
  if (error != null) return <ErrorNotice error={error} />;
  if (!data || data.period.key !== period) return <SkeletonRows rows={8} label="Loading the one-pager" />;
  async function pdf() {
    setFailed(null);
    try { await downloadOnePager(personId, period); } catch (e) { setFailed(e); }
  }
  return (
    <div data-testid="one-pager" className="mx-auto max-w-[800px] space-y-3">
      <PageHeader title={data.person.name}
        description={[data.person.title, data.person.department, data.person.manager && `Manager: ${data.person.manager}`, data.period.label].filter(Boolean).join(" · ")}
        actions={<div className="flex flex-wrap gap-2 print:hidden">
          <PeriodSelect value={period} onChange={onPeriod} />
          <ButtonLink href={recordHref(personId, period)}>Full record</ButtonLink>
          <Button onClick={() => window.print()}>Print</Button>
          {CONTRIBUTION_USES_API && <Button onClick={pdf}>Download PDF</Button>}
        </div>} />
      {failed != null && <ErrorNotice error={failed} />}
      <div className="text-xs text-ink-muted">
        <p>{data.context.workload.sentence}</p>
        {data.context.lines.map((l) => <p key={l.id}>{l.sentence}</p>)}
      </div>
      <div className="grid gap-4 sm:grid-cols-2 print:grid-cols-2">
        <Bars title="Verified wins over time" data={data.charts.wins_over_time} />
        <Bars title="Goals by status" data={data.charts.goals_status} />
        <Bars title="Work done by kind" data={data.charts.work_by_kind} />
        <Trend title="OEE" data={data.charts.line_trend} />
      </div>
      <ul aria-label="Numbers" className="grid grid-cols-2 gap-x-4 text-sm sm:grid-cols-3 print:grid-cols-3">
        {data.metrics.map((m) => <li key={m.key} title={m.sentence}>{m.label}: <span className="font-semibold tabular-nums">{m.display}</span></li>)}
      </ul>
      <section aria-label="Top verified wins" className="text-sm">
        <h2 className="font-semibold text-ink">Top verified wins</h2>
        {data.top_wins.length === 0 ? <p className="text-ink-muted">No verified win in this period.</p> : (
          <ul>{data.top_wins.map((w) => <li key={w.href}><Link href={w.href} className="underline">{w.title}</Link> ({w.role}, {w.on}): {minutesText(w.minutes_per_month)} a month recovered
            {w.savings_per_month != null && `, ${costText(w.savings_per_month)} a month saved`}</li>)}</ul>
        )}
      </section>
      <section aria-label="Open goals" className="text-sm">
        <h2 className="font-semibold text-ink">Open goals</h2>
        {data.open_goals.length === 0 ? <p className="text-ink-muted">No open goal.</p> : <ul>{data.open_goals.map((g) => <li key={g.id}>{g.title} (due {g.due})</li>)}</ul>}
      </section>
      <section aria-label="Notes" className="space-y-1 text-sm">
        <h2 className="font-semibold text-ink">Note from {data.person.name}</h2>
        <p>{data.notes.person?.text ?? "No note."}</p>
        <h2 className="font-semibold text-ink">Manager&apos;s note</h2>
        <p>{data.notes.manager?.text ?? "No note."}</p>
      </section>
      <Footer text={data.footer} />
    </div>
  );
}
