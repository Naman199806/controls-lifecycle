"use client";
/**
 * Line cockpit (brief 123): one screen that says how the line is doing and what to do today.
 * Health strip (OEE today / this week / target, A-P-Q, red-amber-green), top 3 losses in minutes and dollars,
 * "Do today" (at most 7, each with the reason it is there), projects, and what changed this week.
 * Order, colours and dollars come from the server's fixed rules; nothing here is written by an AI.
 * Read-only toward PLCs, MES and CMMS. Every empty card says what to connect or upload.
 */
import Link from "next/link";
import { useState } from "react";
import { MetricValue } from "@/components/metric/metric-value";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Stat, cx } from "@/components/ui/primitives";
import { NotReadNotice } from "@/features/kpis/gap-notice";
import { fromRatio, minutesText, ratioText } from "@/features/metric-source/format";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getCockpit, getCockpitDigest } from "./api";
import { DowntimeSource } from "@/components/metric/downtime-source";
import { KIND_LABEL, STATE_DOT, STATE_TEXT, STATE_TONE, dayLabel, money, todayCount, trendLabel } from "./logic";
import type { Cockpit, CockpitChange } from "./types";
import { WhatChangedCard } from "@/features/what-changed/what-changed-card";

const ROW = "flex min-h-[44px] flex-col gap-1 px-4 py-2.5 hover:bg-surface-sunken focus-visible:outline-2 focus-visible:outline-accent sm:flex-row sm:items-center sm:justify-between";

function HealthStrip({ c }: { c: Cockpit }) {
  const h = c.health;
  const owner = { id: c.line_id, name: c.line };
  return (
    <section aria-label="Line health" className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className={cx("inline-block h-3 w-3 rounded-full", STATE_DOT[h.state])} aria-hidden />
        <Badge tone={STATE_TONE[h.state]}>{STATE_TEXT[h.state]}</Badge>
        <span className="text-sm text-ink">{h.label}</span>
        <span className="text-xs text-ink-muted">{h.has_data ? trendLabel(h.trend, h.oee_points_change) : ""}</span>
      </div>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="OEE today" value={<MetricValue kpi="oee" value={fromRatio(h.today.oee)} owner={owner} period="today" />} />
        <Stat label="OEE this week" value={<MetricValue kpi="oee" value={fromRatio(h.week.oee)} owner={owner} period="this week so far" />} tone={h.state === "red" ? "danger" : h.state === "amber" ? "accent" : undefined}
          hint={h.previous_week.oee != null ? `Last week ${ratioText(h.previous_week.oee)}` : undefined} />
        <Stat label="Target" value={ratioText(h.target)} hint="Green at target, amber within 10 points" />
        <Stat label="Availability · performance · quality"
          value={<span className="text-lg">{ratioText(h.week.availability)} · {ratioText(h.week.performance)} · {ratioText(h.week.quality)}</span>} hint="This week" />
      </div>
      {h.empty && <EmptyState title="No OEE yet" body={h.empty} />}
      <details className="text-xs text-ink-muted">
        <summary className="cursor-pointer py-1">How this colour is decided</summary>
        <p className="mt-1">{h.rule} {h.target_source}</p>
        {h.source && <p className="mt-1">{h.source}</p>}
      </details>
    </section>
  );
}

function Losses({ c }: { c: Cockpit }) {
  const l = c.losses;
  return (
    <Card aria-label="Top losses this week">
      <CardHeader title="Top 3 losses this week" subtitle={`${l.window ? `${l.window}. ` : ""}Downtime minutes × ${money(l.cost_per_hour)} an hour. ${l.cost_source}`} />
      {l.downtime && <div className="px-4 pt-2"><DowntimeSource down={l.downtime} lineId={c.line_id} /></div>}
      {l.rows.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">{l.empty}</p> : (
        <ol className="divide-y divide-line">
          {l.rows.map((r, n) => (
            <li key={r.key} className="flex flex-col gap-1 px-4 py-2.5 sm:flex-row sm:items-center sm:justify-between">
              <span className="min-w-0">
                {/* Brief 144: the loss opens where it is explained (the machine's downtime by reason). */}
                {r.machine_id
                  ? <Link href={`/machines/${encodeURIComponent(r.machine_id)}/performance`} className="text-sm font-medium text-ink underline-offset-2 hover:underline">{n + 1}. {r.label}</Link>
                  : <span className="text-sm font-medium text-ink">{n + 1}. {r.label}</span>}
                {r.machine_name && (
                  <span className="ml-2 text-xs text-ink-muted">
                    <Link href={r.machine_href ?? "#"} className="underline">{r.machine_name}</Link>
                    {r.history_href && <> · <Link href={r.history_href} className="underline">Fault history</Link></>}
                  </span>
                )}
              </span>
              <span className="flex items-center gap-2 text-sm tabular-nums">
                <span className="text-ink-muted">{minutesText(r.minutes)}</span>
                <Badge tone="danger">{money(r.dollars)}</Badge>
              </span>
            </li>
          ))}
        </ol>
      )}
    </Card>
  );
}

function DoToday({ c }: { c: Cockpit }) {
  const d = c.do_today;
  return (
    <Card aria-label="Do today">
      <CardHeader title={`Do today (${todayCount(d.items.length, d.total)})`}
        subtitle="Ranked by fixed rules. Each item says why it is here." />
      {d.notes.map((n) => <p key={n} className="mx-4 mt-3 rounded-md bg-accent-soft px-3 py-2 text-sm text-accent-strong">{n}</p>)}
      {d.items.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">{d.empty}</p> : (
        <ol className="divide-y divide-line" aria-label="Do today list">
          {d.items.map((i) => (
            <li key={`${i.kind}-${i.ref}`}>
              <Link href={i.href} className={ROW}>
                <span className="min-w-0">
                  <span className="text-sm font-medium text-ink">{i.rank}. {i.title}</span>
                  <span className="mt-0.5 block text-xs text-ink-muted">{i.why}</span>
                </span>
                <span className="flex flex-wrap items-center gap-1.5">
                  <Badge tone={i.kind === "incident" ? "danger" : i.kind === "obsolete_no_spare" ? "accent" : "neutral"}>{KIND_LABEL[i.kind]}</Badge>
                  {i.machine && <span className="text-xs text-ink-muted">{i.machine}</span>}
                </span>
              </Link>
            </li>
          ))}
        </ol>
      )}
      {d.hidden > 0 && <p className="border-t border-line px-4 py-2 text-xs text-ink-muted">{d.hidden} more not shown. Clear the top items to see them.</p>}
    </Card>
  );
}

function Projects({ c }: { c: Cockpit }) {
  if (!c.projects) return null;                              // projects are not set up: hide the card
  const p = c.projects;
  return (
    <Card aria-label="Projects">
      <CardHeader title="Projects" subtitle="Open projects on this line" />
      {p.rows.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">{p.empty}</p> : (
        <ul className="divide-y divide-line">
          {p.rows.map((r) => (
            <li key={r.id}>
              <Link href={r.href} className={ROW}>
                <span className="text-sm font-medium text-ink">{r.title}</span>
                <span className="flex items-center gap-1.5 text-xs text-ink-muted">
                  <Badge>{r.status}</Badge>{r.owner && <span>{r.owner}</span>}{r.due_on && <span>due {dayLabel(r.due_on)}</span>}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function ChangeList({ title, rows, empty }: { title: string; rows: CockpitChange[]; empty: string | null }) {
  return (
    <div>
      <h3 className="px-4 pt-3 text-xs font-semibold text-ink-muted">{title}</h3>
      {rows.length === 0 ? <p className="px-4 py-2 text-sm text-ink-muted">{empty}</p> : (
        <ul className="divide-y divide-line">
          {rows.map((r) => (
            <li key={r.id}>
              <Link href={r.href} className={ROW}>
                <span className="min-w-0"><span className="text-sm text-ink">{r.title}</span>
                  {r.detail && <span className="block text-xs text-ink-muted">{r.detail}</span>}</span>
                <span className="text-xs text-ink-muted">{dayLabel(r.when)}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Changed({ c }: { c: Cockpit }) {
  const ch = c.changed;
  return (
    <Card aria-label="What changed">
      <CardHeader title="What changed this week" subtitle={`Since ${dayLabel(ch.since)}. Line main, PLC programs and process parameters.`} />
      <div className="grid gap-0 lg:grid-cols-3 lg:divide-x lg:divide-line">
        <ChangeList title="Line main" rows={ch.main} empty={ch.empty_main} />
        <ChangeList title="PLC changes" rows={ch.plc} empty={ch.empty_plc} />
        <ChangeList title="Parameter changes" rows={ch.parameters} empty={ch.empty_parameters} />
      </div>
    </Card>
  );
}

function DigestPreview({ lineId }: { lineId: string }) {
  const [open, setOpen] = useState(false);
  const digest = useLoad(() => (open ? getCockpitDigest(lineId) : Promise.resolve(null)), [lineId, open]);
  return (
    <div>
      <Button size="sm" className="min-h-11 md:min-h-0" onClick={() => setOpen((v) => !v)} aria-expanded={open}>{open ? "Hide morning digest" : "Preview morning digest"}</Button>
      {open && (
        <div className="mt-2 rounded-lg border border-line bg-surface-sunken px-4 py-3" role="region" aria-label="Morning digest">
          {digest.error != null ? <ErrorNotice error={digest.error} /> : !digest.data ? <p className="text-sm text-ink-muted">Loading…</p> : (
            <>
              <p className="text-sm font-medium text-ink">{digest.data.subject}</p>
              <pre className="mt-2 whitespace-pre-wrap text-xs text-ink-muted">{digest.data.text}</pre>
              <p className="mt-2 text-xs text-ink-faint">Sent at your shift start by email or Teams, using your notification schedule. One screen, no attachments.</p>
            </>
          )}
        </div>
      )}
    </div>
  );
}

export function LineCockpit({ lineId }: { lineId: string }) {
  const res = useLoad(() => getCockpit(lineId), [lineId]);
  if (res.error != null) return <ErrorNotice error={res.error} />;
  if (!res.data) return <SkeletonRows rows={5} label="Loading the line cockpit" />;
  const c = res.data;
  return (
    <section aria-label="Line cockpit" className="space-y-4">
      <NotReadNotice value={c.not_read} />
      <HealthStrip c={c} />
      <div className="grid gap-4 lg:grid-cols-2">
        <DoToday c={c} />
        <div className="space-y-4">
          <Losses c={c} />
          <Projects c={c} />
        </div>
      </div>
      <WhatChangedCard lineId={lineId} />
      <Changed c={c} />
      <DigestPreview lineId={lineId} />
    </section>
  );
}
