"use client";
/** Admin › Pilot command › one pilot (brief 306): risks, the go / no-go checklist, data health, use by role and team
 *  (never by person), value against the baseline, support, and the weekly note we edit and send ourselves. Every
 *  number and every verdict comes from the API's fixed rules. */
import { DowntimeSource } from "@/components/metric/downtime-source";
import { minutesText } from "@/features/metric-source/format";
import { useT } from "@/lib/i18n/use-locale";
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, ButtonLink, Card, CardHeader, Input, PageHeader, Stat, Table, Td, Th } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import { getPilotCommand, getPilotNote } from "./api";
import {
  CHECK_LABEL, CHECK_TONE, DECISION_LABEL, DECISION_TONE, DIRECTION_LABEL, DIRECTION_TONE, RAG_LABEL, RAG_TONE,
  change, day, fmt, noteText, when,
} from "./logic";
import type { CommandGroup, CommandNote, CommandPage } from "./types";

const TAP = "min-h-11 md:min-h-0";

function Risks({ page }: { page: CommandPage }) {
  return (
    <Card>
      <CardHeader title="Risks" subtitle="From fixed rules, each with where to act." />
      {page.risks.length ? (
        <ul className="divide-y divide-line" aria-label="Risks">
          {page.risks.map((r) => (
            <li key={`${r.rule}-${r.message}`} className="flex items-start gap-3 px-4 py-3">
              <Badge tone={r.severity === "red" ? "danger" : "accent"}>{r.severity === "red" ? "Red" : "Amber"}</Badge>
              <div className="min-w-0 flex-1 space-y-2">
                <p className="text-sm text-ink">{r.message}</p>
                <ButtonLink size="sm" className={TAP} href={r.href}>{r.action}</ButtonLink>
              </div>
            </li>
          ))}
        </ul>
      ) : <p className="px-4 py-3 text-sm text-ink-muted">{page.ended ? "The pilot is finished." : "No rule has fired."}</p>}
    </Card>
  );
}

function Checklist({ page }: { page: CommandPage }) {
  return (
    <Card>
      <CardHeader title={page.ended ? "Go / no-go" : "Go / no-go so far"}
        subtitle="A rule's suggestion. The decision is ours and the sponsor's."
        actions={<Badge tone={DECISION_TONE[page.decision]}>{DECISION_LABEL[page.decision]}</Badge>} />
      <ul className="divide-y divide-line" aria-label="Go or no-go checklist">
        {page.checklist.map((c) => (
          <li key={c.key} className="flex items-start justify-between gap-3 px-4 py-3">
            <div className="min-w-0">
              <p className="text-sm text-ink">{c.label}</p>
              <p className="text-xs text-ink-muted">{c.detail}</p>
            </div>
            <Badge tone={CHECK_TONE[c.state]}>{CHECK_LABEL[c.state]}</Badge>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function Data({ page }: { page: CommandPage }) {
  const d = page.data;
  return (
    <section aria-label="Data health" className="space-y-2">
      <h2 className="text-sm font-semibold text-ink">Data health</h2>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Newest data" value={d.state === "ok" ? "Fresh" : d.state === "stale" ? "Stale" : "None"}
          tone={d.state === "ok" ? undefined : "danger"} hint={when(d.newest_data_at)} />
        <Stat label="Connections fresh" value={`${d.connections_fresh} of ${d.connections_on}`} hint="Data in the last 4 hours" />
        <Stat label="Collector heartbeat" value={d.collectors ? day(d.collector_heartbeat_at) : "None"}
          hint={d.collectors ? when(d.collector_heartbeat_at) : "No collector installed"} />
        <Stat label="Data guards fired, 7 days" value={d.guard_fires_7d} hint={d.guard_fires_7d ? `Last ${when(d.last_guard_at)}` : "Frozen or suspect signals"} />
      </div>
    </section>
  );
}

function Groups({ title, rows }: { title: "Role" | "Team"; rows: CommandGroup[] }) {
  return (
    <Table aria-label={`Active people by ${title.toLowerCase()}`}>
      <thead><tr><Th>{title}</Th><Th>Active, 7 days</Th><Th>Last activity</Th></tr></thead>
      <tbody>
        {rows.map((g) => (
          <tr key={g.name}>
            <Td>{g.name}</Td>
            <Td className="tabular-nums">{g.active} of {g.people}</Td>
            <Td className="text-ink-muted">{day(g.last_active_on)}</Td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}

function Adoption({ page }: { page: CommandPage }) {
  const a = page.adoption;
  const work = [
    ["Captures", a.this_week.captures, a.pilot_to_date.captures],
    ["Work orders closed", a.this_week.tickets_closed + a.this_week.cmms_closed, a.pilot_to_date.tickets_closed + a.pilot_to_date.cmms_closed],
    ["Handovers signed", a.this_week.handovers_signed, a.pilot_to_date.handovers_signed],
  ] as const;
  return (
    <section aria-label="Adoption" className="space-y-2">
      <h2 className="text-sm font-semibold text-ink">Adoption, by role and team, never by person</h2>
      <div className="grid gap-3 lg:grid-cols-2">
        {a.roles.length ? <Groups title="Role" rows={a.roles} />
          : <p className="text-sm text-ink-muted">No one is on the line&apos;s member list.</p>}
        {a.teams.length ? <Groups title="Team" rows={a.teams} /> : null}
      </div>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {work.map(([label, week, all]) => <Stat key={label} label={`${label}, this week`} value={week} hint={`${all} in the pilot`} />)}
        <Stat label="Weekly review" value={a.review_held_this_week ? "Held" : "Not yet"}
          hint={`${a.reviews_held} of ${a.full_weeks} full weeks`} />
      </div>
    </section>
  );
}

function Value({ page }: { page: CommandPage }) {
  const v = page.value;
  const { t } = useT();
  return (
    <Card>
      <CardHeader title="Value: baseline against now"
        subtitle={`Baseline ${day(v.baseline_from)} to ${day(v.baseline_to)}${v.baseline_locked ? ", locked before go-live" : ", not locked"}. Now ${day(v.now_from)} to ${day(v.now_to)}.`}
        actions={<Badge tone={v.confidence === "none" ? "neutral" : "info"}>Confidence: {v.confidence}</Badge>} />
      <div className="space-y-3 p-4">
        {v.downtime && (
          <div data-testid="pilot-command-downtime">
            <p className="text-sm text-ink">{t("downtime.period", { minutes: minutesText(v.downtime.minutes), stops: v.downtime.stops })}</p>
            <DowntimeSource down={v.downtime} />
          </div>
        )}
        <p className="text-sm text-ink">{v.message}</p>
        <p className="text-xs text-ink-muted">{v.confidence_words}</p>
        {v.kpis.length > 0 && (
          <Table aria-label="KPIs, baseline and now">
            <thead><tr><Th>KPI</Th><Th>Baseline</Th><Th>Now</Th><Th>Change</Th><Th>Trend</Th></tr></thead>
            <tbody>
              {v.kpis.map((k) => (
                <tr key={k.key}>
                  <Td>{k.label}</Td>
                  <Td className="tabular-nums">{fmt(k.baseline)}</Td>
                  <Td className="tabular-nums">{fmt(k.now)}</Td>
                  <Td className="tabular-nums">{change(k)}</Td>
                  <Td><Badge tone={DIRECTION_TONE[k.direction]}>{DIRECTION_LABEL[k.direction]}</Badge></Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
        {v.criteria.length > 0 && (
          <ul className="space-y-1 text-sm" aria-label="Agreed success criteria">
            {v.criteria.map((c) => (
              <li key={c.key} className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-ink">{c.label}</span>
                <span className="text-ink-muted">
                  {c.value === null || c.value === undefined ? "No value yet" : `${fmt(c.value)} so far`}
                  {c.confirmed_met === true ? ", confirmed met" : c.confirmed_met === false ? ", confirmed not met" : ", not confirmed"}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}

function Support({ page }: { page: CommandPage }) {
  const s = page.support;
  const hours = (h: number | null | undefined) => (h === null || h === undefined ? "–" : `${fmt(h)} h`);
  return (
    <section aria-label="Support" className="space-y-2">
      <h2 className="text-sm font-semibold text-ink">Support</h2>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Open tickets at the plant" value={s.open_tickets} hint={`${s.urgent_tickets} urgent, ${s.overdue_tickets} overdue`} />
        <Stat label="Requests to us, open" value={s.requests_open} hint={`${s.requests_total} raised in the pilot`} />
        <Stat label="Waiting for our reply" value={s.requests_unanswered} tone={s.requests_unanswered ? "danger" : undefined}
          hint={`Oldest ${hours(s.oldest_unanswered_hours)}`} />
        <Stat label="Median first reply" value={hours(s.median_first_reply_hours)} />
      </div>
      <p className="text-xs text-ink-muted">Errors and slow pages are on <Link href="/admin/health" className="underline">Health checks</Link>.</p>
    </section>
  );
}

function NoteEditor({ note }: { note: CommandNote }) {
  const [subject, setSubject] = useState(note.subject);
  const [body, setBody] = useState(note.text);
  const [copied, setCopied] = useState<"yes" | "no" | null>(null);
  async function copy() {
    try {
      await navigator.clipboard.writeText(noteText(subject, body));
      setCopied("yes");
    } catch {
      setCopied("no");
    }
  }
  return (
    <div className="space-y-3 p-4">
      <label className="block text-xs font-medium text-ink">Subject
        <Input className="mt-1" value={subject} onChange={(e) => { setSubject(e.target.value); setCopied(null); }} />
      </label>
      <label className="block text-xs font-medium text-ink">Note
        <textarea className="mt-1 block w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm font-normal text-ink focus:border-focus focus:outline-2 focus:outline-focus"
          rows={16} value={body} onChange={(e) => { setBody(e.target.value); setCopied(null); }} />
      </label>
      <div className="flex flex-wrap items-center gap-3">
        <Button size="sm" variant="primary" className={TAP} onClick={copy}>Copy note</Button>
        <p role="status" className="text-xs text-ink-muted">
          {copied === "yes" ? "Copied" : copied === "no" ? "Could not copy: select the text and copy it." : note.written_by}
        </p>
      </div>
    </div>
  );
}

function Note({ planId }: { planId: string }) {
  const { data, error } = useLoad(() => getPilotNote(planId), [planId]);
  return (
    <Card>
      <CardHeader title="Weekly note for the sponsor" subtitle="A draft from the facts above. We edit it and send it ourselves; nothing is sent from here." />
      {error ? <div className="p-4"><ErrorNotice error={error} /></div> : data ? <NoteEditor note={data} /> : <div className="p-4"><SkeletonRows rows={4} /></div>}
    </Card>
  );
}

export function PilotCommandView({ planId }: { planId: string }) {
  const { data: page, error, reload } = useLoad(() => getPilotCommand(planId), [planId]);
  return (
    <div className="mx-auto max-w-7xl space-y-4">
      {error ? (
        <div className="space-y-2">
          <ErrorNotice error={error} />
          <div className="flex gap-2">
            <Button size="sm" className={TAP} onClick={reload}>Try again</Button>
            <ButtonLink size="sm" className={TAP} href="/admin/pilot-command">Back to pilots</ButtonLink>
          </div>
        </div>
      ) : null}
      {!page && !error && <SkeletonRows rows={8} />}
      {page && (
        <>
          <PageHeader eyebrow={<Link href="/admin/pilot-command" className="hover:underline">Admin · Pilot command</Link>}
            title={`${page.plant} · ${page.line}`}
            description={`${page.tenant} · ${page.ended ? "finished" : `week ${page.week} of ${page.weeks_total}`} · ${day(page.start)} to ${day(page.end)} · as of ${day(page.as_of)}`}
            actions={<div className="flex flex-wrap items-center gap-2">
              {!API_CONFIGURED && <Badge tone="info">Sample data</Badge>}
              <Badge tone={RAG_TONE[page.status]}>{RAG_LABEL[page.status]}</Badge>
              <ButtonLink size="sm" className={TAP} href={`/admin/pilots/${encodeURIComponent(page.plan_id)}`}>Weekly check-in</ButtonLink>
            </div>} />
          <div className="grid gap-4 xl:grid-cols-2"><Risks page={page} /><Checklist page={page} /></div>
          <Data page={page} />
          <Adoption page={page} />
          <Value page={page} />
          <Support page={page} />
          <Note planId={page.plan_id} />
          <p className="text-xs text-ink-faint">{page.rules_source}</p>
        </>
      )}
    </div>
  );
}
