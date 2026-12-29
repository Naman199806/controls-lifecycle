"use client";
/** Admin › Pilots › one pilot (brief 147): the one-page weekly check-in. Criteria with this week's value and trend,
 *  the impact so far (rules.impact, with its comparability notes), stops and how many were handled with Racklore,
 *  answers by verdict, data still missing, and the three things to raise, each pointing at its record. Fixed rules
 *  decide every flag. Print friendly. The text to paste is copied, never sent. */
import { DowntimeSource } from "@/components/metric/downtime-source";
import { minutesText } from "@/features/metric-source/format";
import { useT } from "@/lib/i18n/use-locale";
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, ButtonLink, Card, CardHeader, PageHeader, Stat, Table, Td, Th } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import { getPilotWeek } from "./api";
import {
  RAG_LABEL, RAG_TONE, RULE_LABEL, STATE_LABEL, STATE_TONE, TREND_ARROW, TREND_LABEL, criterionValue, fmt, refHref,
  refLabel, toPlainText, weekLabel, windowLabel,
} from "./logic";
import type { PilotWeek, PilotWeekFlag } from "./types";

function RefLink({ refId, page }: { refId: string; page: PilotWeek }) {
  const href = refHref(refId, page);
  const label = <span className="font-mono text-xs">{refLabel(refId)}</span>;
  return href ? <Link href={href} className="text-accent-strong underline-offset-2 hover:underline print:no-underline">{label}</Link> : label;
}

function FlagList({ flags, page, numbered }: { flags: PilotWeekFlag[]; page: PilotWeek; numbered?: boolean }) {
  return (
    <ol className="divide-y divide-line">
      {flags.map((f, i) => (
        <li key={`${f.rule}-${f.ref}-${i}`} className="flex flex-wrap items-start gap-x-3 gap-y-1 px-4 py-3">
          {numbered && <span className="w-5 shrink-0 font-semibold tabular-nums text-ink">{i + 1}.</span>}
          <div className="min-w-0 flex-1 space-y-1">
            <p className="text-sm text-ink">{f.message}</p>
            <p className="flex flex-wrap items-center gap-2 text-xs text-ink-muted">
              <Badge tone={f.severity === "red" ? "danger" : "accent"}>{f.severity === "red" ? "Red" : "Amber"}</Badge>
              <span>Rule: {RULE_LABEL[f.rule]}</span>
              <span aria-hidden>·</span>
              <span>Record: <RefLink refId={f.ref} page={page} /></span>
            </p>
          </div>
        </li>
      ))}
    </ol>
  );
}

function Criteria({ page }: { page: PilotWeek }) {
  if (!page.criteria.length) {
    return <p className="px-4 py-3 text-sm text-ink-muted">No success criteria agreed on the pilot plan yet.</p>;
  }
  return (
    <>
      <div className="hidden md:block">
        <Table>
          <thead><tr><Th>Criterion</Th><Th>This week</Th><Th>Last week</Th><Th>Trend</Th><Th>State</Th></tr></thead>
          <tbody>
            {page.criteria.map((c) => (
              <tr key={c.key}>
                <Td className="max-w-md"><div className="text-ink">{c.label}</div><div className="text-xs text-ink-muted">{c.reason}</div></Td>
                <Td className="tabular-nums font-medium text-ink">{criterionValue(c)}</Td>
                <Td className="tabular-nums text-ink-muted">{c.previous === null ? "–" : fmt(c.previous)}</Td>
                <Td><span aria-hidden className="mr-1">{TREND_ARROW[c.trend]}</span><span className="text-ink-muted">{TREND_LABEL[c.trend]}</span></Td>
                <Td><Badge tone={STATE_TONE[c.state]}>{STATE_LABEL[c.state]}</Badge></Td>
              </tr>
            ))}
          </tbody>
        </Table>
      </div>
      <ul className="divide-y divide-line md:hidden">
        {page.criteria.map((c) => (
          <li key={c.key} className="space-y-1 px-4 py-3">
            <div className="flex items-start justify-between gap-2">
              <span className="text-sm text-ink">{c.label}</span>
              <Badge tone={STATE_TONE[c.state]}>{STATE_LABEL[c.state]}</Badge>
            </div>
            <div className="text-sm tabular-nums"><span className="font-medium text-ink">{criterionValue(c)}</span>
              <span className="text-ink-muted"> · last week {c.previous === null ? "none" : fmt(c.previous)} · {TREND_LABEL[c.trend]}</span></div>
            <div className="text-xs text-ink-muted">{c.reason}</div>
          </li>
        ))}
      </ul>
    </>
  );
}

function Impact({ page }: { page: PilotWeek }) {
  const im = page.impact;
  return (
    <Card>
      <CardHeader title="Impact so far" subtitle="Downtime minutes recovered, from the impact rule: the 30 days before the pilot against the pilot so far." />
      <div className="space-y-2 px-4 py-3 text-sm">
        {im ? (
          <>
            <p className="text-ink">{im.headline}</p>
            {im.status === "ok" && (
              <p className="tabular-nums text-ink-muted">MTTR {fmt(im.mttr_before_minutes)} to {fmt(im.mttr_after_minutes)} min · repeat stops {im.repeat_stops_before ?? "–"} to {im.repeat_stops_after ?? "–"}</p>
            )}
            {im.notes.length > 0 && (
              <ul className="list-disc space-y-0.5 pl-5 text-ink-muted">{im.notes.map((n) => <li key={n}>{n}</li>)}</ul>
            )}
          </>
        ) : <p className="text-ink-muted">Not computed yet.</p>}
      </div>
    </Card>
  );
}

function CopyText({ page }: { page: PilotWeek }) {
  const [copied, setCopied] = useState(false);
  const text = toPlainText(page);
  return (
    <Card className="print:hidden">
      <CardHeader title="Text to paste" subtitle="Copy it into your own email. Racklore never sends it."
        actions={<Button size="sm" className="min-h-11 md:min-h-0" variant="primary" onClick={async () => {
          await navigator.clipboard.writeText(text); setCopied(true); setTimeout(() => setCopied(false), 2000);
        }}>{copied ? "Copied" : "Copy text"}</Button>} />
      <pre className="overflow-x-auto whitespace-pre-wrap px-4 py-3 font-mono text-xs leading-relaxed text-ink">{text}</pre>
    </Card>
  );
}

function WeekPicker({ page, onPick, latest }: { page: PilotWeek; onPick: (w: number) => void; latest: number }) {
  const weeks = Array.from({ length: page.weeks_total }, (_, i) => i + 1);
  return (
    <nav aria-label="Pilot week" className="flex flex-wrap gap-1.5 print:hidden">
      {weeks.map((w) => (
        <Button key={w} size="sm" className="min-h-11 md:min-h-0" variant={w === page.week ? "primary" : "secondary"} aria-current={w === page.week ? "page" : undefined}
          disabled={w > latest} title={w > latest ? "Not started yet" : undefined}
          onClick={() => onPick(w)}>Week {w}</Button>
      ))}
    </nav>
  );
}

function Body({ page, onPick, latest }: { page: PilotWeek; onPick: (w: number) => void; latest: number }) {
  const { t } = useT();
  const a = page.answers;
  const rest = page.flags.slice(page.to_raise.length);
  return (
    <div className="space-y-4">
      <PageHeader eyebrow={<Link href="/admin/pilots" className="hover:underline">Admin · Pilots</Link>}
        title={`${page.plant} · ${page.line}`}
        description={`${page.tenant} · ${weekLabel(page)} (${windowLabel(page)}) · day ${page.pilot_day} of ${page.pilot_days}${page.is_current ? ", so far" : ""}`}
        actions={<div className="flex items-center gap-2 print:hidden">
          {!API_CONFIGURED && <Badge tone="info">Sample data</Badge>}
          <Button size="sm" className="min-h-11 md:min-h-0" onClick={() => window.print()}>Print or save as PDF</Button>
        </div>} />
      <div className="flex flex-wrap items-center justify-between gap-3">
        <WeekPicker page={page} onPick={onPick} latest={latest} />
        <p className="flex items-center gap-2 text-sm">
          <span className="text-ink-muted">Status</span>
          <Badge tone={RAG_TONE[page.status]}>{RAG_LABEL[page.status]}</Badge>
        </p>
      </div>

      <Card>
        <CardHeader title="To raise on the call" subtitle="At most three, from fixed rules, each with the record behind it." />
        {page.to_raise.length ? <FlagList flags={page.to_raise} page={page} numbered />
          : <p className="px-4 py-3 text-sm text-ink-muted">Nothing flagged this week. Ask what would make next week better.</p>}
      </Card>

      <Card>
        <CardHeader title="Success criteria" subtitle="From the pilot plan. This week's value is the latest evidence up to the end of the week." />
        <Criteria page={page} />
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Impact page={page} />
        <div className="grid grid-cols-2 gap-3">
          {page.downtime && (
            <div className="col-span-2" data-testid="pilot-week-downtime">
              <p className="text-sm text-ink">{t("downtime.period", { minutes: minutesText(page.downtime.minutes), stops: page.downtime.stops })}</p>
              <DowntimeSource down={page.downtime} sourceLine={page.line_id} />
            </div>
          )}
          <Stat label="Stops logged" value={page.stops.logged} hint={`${page.stops.open_at_end} still open`} />
          <Stat label="Handled with Racklore" value={page.stops.handled_with_racklore}
            hint="AI suggestion on the stop, or an answer for that machine while it was down" />
          <Stat label="Answers shown" value={a.shown}
            hint={a.previous_week_shown === null ? "Week 1" : `${a.previous_week_shown} last week`} />
          <Stat label="Confirmed · rejected" value={`${a.confirmed} · ${a.rejected}`}
            tone={a.rejected ? "danger" : undefined} hint={`${a.partly} partly right · ${a.unanswered} unanswered`} />
        </div>
      </div>

      <Card>
        <CardHeader title="Data still missing" />
        {page.gaps.length ? (
          <ul className="divide-y divide-line">
            {page.gaps.map((g) => (
              <li key={`${g.key}-${g.ref}`} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-sm">
                <span className="text-ink">{g.message}</span><RefLink refId={g.ref} page={page} />
              </li>
            ))}
          </ul>
        ) : <p className="px-4 py-3 text-sm text-ink-muted">Nothing missing: stops logged and evidence fresh.</p>}
      </Card>

      {rest.length > 0 && (
        <Card>
          <CardHeader title="Also flagged" subtitle="Rules that fired beyond the first three." />
          <FlagList flags={rest} page={page} />
        </Card>
      )}

      <CopyText page={page} />
      <p className="text-xs text-ink-faint">Rules {page.method_version}. Read-only: nothing here writes to a PLC, MES or CMMS, and nothing is sent to the plant.</p>
    </div>
  );
}

export function PilotWeekPage({ planId }: { planId: string }) {
  const [week, setWeek] = useState<number | undefined>(undefined);
  const { data, error, reload } = useLoad(() => getPilotWeek(planId, week), [planId, week]);
  // The current week, from the first load (no week asked): later weeks have not started and cannot be opened.
  const [latest, setLatest] = useState<number | null>(null);
  if (data && week === undefined && data.is_current && latest !== data.week) setLatest(data.week);
  return (
    <div className="mx-auto max-w-[1400px] space-y-4">
      {error ? (
        <div className="space-y-3">
          <ErrorNotice error={error} />
          <div className="flex gap-2 print:hidden">
            <Button size="sm" className="min-h-11 md:min-h-0" onClick={reload}>Try again</Button>
            <ButtonLink size="sm" className="min-h-11 md:min-h-0" href="/admin/pilots">Back to pilots</ButtonLink>
          </div>
        </div>
      ) : null}
      {!data && !error && <SkeletonRows rows={8} />}
      {data && <Body page={data} onPick={setWeek} latest={Math.max(latest ?? data.week, data.week)} />}
    </div>
  );
}
