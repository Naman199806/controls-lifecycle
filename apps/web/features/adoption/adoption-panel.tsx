"use client";
/** Adoption per line (brief 148): are the techs using Racklore when the line stops? Team level by default (per shift,
 *  day, channel and role); a coaching view by name, never ranked, for the line's owners and admins only. Every number
 *  and nudge comes from the server's fixed rules (rules.adoption). */
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Select, Stat } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getLineAdoption } from "./api";
import {
  ROLE_LABEL, activePeople, barWidth, dayLabel, failingChannels, groupLine, minutes, orderedNudges, pct, plural,
  refsLine, roleLine, tryHref, whenLabel,
} from "./logic";
import type { AdoptionGroup, AdoptionNudge, AdoptionView, LineAdoption } from "./types";

const DAYS = [7, 14, 30, 90];

function Bar({ share }: { share: number | null }) {
  return (
    <div className="h-2 flex-1 rounded-full bg-surface-sunken" aria-hidden>
      <div className="h-2 rounded-full bg-accent" style={{ width: `${barWidth(share)}%` }} />
    </div>
  );
}

function GroupList({ rows, label }: { rows: AdoptionGroup[]; label: (k: string) => string }) {
  return (
    <ul className="divide-y divide-line">
      {rows.map((g) => (
        <li key={g.key} className="space-y-1.5 px-4 py-3">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <span className="text-sm font-medium text-ink">{label(g.key)}</span>
            <span className="text-sm tabular-nums text-ink">{g.stops ? pct(g.share) : "—"}</span>
          </div>
          <Bar share={g.stops ? g.share : null} />
          <p className="text-xs text-ink-muted">{groupLine(g)}</p>
        </li>
      ))}
    </ul>
  );
}

function NudgeItem({ n, lineId }: { n: AdoptionNudge; lineId: string }) {
  const refs = refsLine(n);
  return (
    <li className="space-y-2 px-4 py-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="text-sm font-semibold text-ink">{n.title}</p>
        {n.audience === "coach" ? <Badge tone="info">Coaching</Badge> : <Badge tone="accent">Rule</Badge>}
      </div>
      <p className="text-sm text-ink-muted">{n.detail}</p>
      <div>
        <p className="text-xs font-medium uppercase tracking-wide text-ink-muted">What to try</p>
        <ul className="mt-1 space-y-1">
          {n.try_this.map((t) => {
            const href = tryHref(t.key, lineId);
            return (
              <li key={t.key} className="text-sm">
                {href ? <Link href={href} className="inline-flex min-h-10 items-center text-accent-strong underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-accent md:min-h-0">{t.label}</Link>
                  : <span className="text-ink">{t.label}</span>}
              </li>
            );
          })}
        </ul>
      </div>
      <p className="text-xs text-ink-faint">{refs ? `${refs}. ` : ""}Source: {n.source}</p>
    </li>
  );
}

export function AdoptionView({ a, onView }: { a: LineAdoption; onView?: (v: AdoptionView) => void }) {
  const totalUses = a.by_channel.reduce((s, c) => s + c.uses + c.failures, 0);
  if (!a.handled.stops && !totalUses) {
    return <EmptyState title="No stops or uses on this line yet"
      body="Once the plant's stop log is imported and techs open troubleshooting, rate an answer or log a fix, you will see here how many stops were handled with Racklore, by shift and by channel."
      action={<Link href={tryHref("show_qr", a.line_id)!} className="text-sm text-accent-strong underline-offset-2 hover:underline">Print the QR labels for this line</Link>} />;
  }
  const people = activePeople(a);
  const unhandled = a.handled.stops - a.handled.handled;
  const nudges = orderedNudges(a.nudges);
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Stat label="Stops handled with Racklore" value={pct(a.handled.share)}
          hint={`${a.handled.handled} of ${plural(a.handled.stops, "stop")}`} tone="accent" />
        <Stat label="Median time to first use" value={minutes(a.median_minutes)} hint="from the stop's start" />
        <Stat label="Stops with no use" value={unhandled} hint={`last ${a.days} days`} tone={unhandled ? "danger" : undefined} />
        <Stat label="People using it" value={people.members ? `${people.active} of ${people.members}` : people.active}
          hint={failingChannels(a) ? `${plural(failingChannels(a), "channel")} failing` : "on the line list"} />
      </div>

      <Card>
        <CardHeader title="What to try" subtitle={nudges.length ? "Raised by fixed rules from this line's records" : undefined} />
        {nudges.length
          ? <ul className="divide-y divide-line">{nudges.map((n) => <NudgeItem key={`${n.rule}-${n.refs.join(",")}-${n.title}`} n={n} lineId={a.line_id} />)}</ul>
          : <p className="px-4 py-3 text-sm text-ink-muted">Nothing to fix right now: every shift used Racklore at its recent stops and every channel answered.</p>}
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader title="By shift" subtitle={a.has_shift_calendar ? "Stops handled with Racklore" : "Set the line's shift calendar to see each shift"} />
          <GroupList rows={a.by_shift} label={(k) => k} />
        </Card>
        <Card>
          <CardHeader title="By channel" subtitle="Each channel counted on its own" />
          <ul className="divide-y divide-line">
            {a.by_channel.map((c) => (
              <li key={c.channel} className="flex flex-wrap items-baseline justify-between gap-2 px-4 py-3">
                <span className="text-sm font-medium text-ink">{c.label}</span>
                <span className="flex flex-wrap items-center gap-2 text-sm tabular-nums text-ink">
                  {plural(c.uses, "use")}
                  {c.failures > 0 && <Badge tone="danger">{plural(c.failures, "failed try", "failed tries")}</Badge>}
                  {c.channel === "chat" && !a.has_chat_channel && <Badge>Not set up</Badge>}
                </span>
              </li>
            ))}
          </ul>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader title="By day" subtitle="Days with a stop or a use" />
          <GroupList rows={[...a.by_day].reverse()} label={dayLabel} />
        </Card>
        <div className="space-y-4">
          <Card>
            <CardHeader title="By role" subtitle="People on the line list who used it at least once" />
            <ul className="divide-y divide-line">
              {a.by_role.map((r) => (
                <li key={r.role} className="flex flex-wrap items-baseline justify-between gap-2 px-4 py-3">
                  <span className="text-sm font-medium text-ink">{ROLE_LABEL[r.role] ?? r.role}</span>
                  <span className="text-sm tabular-nums text-ink-muted">{roleLine(r)}</span>
                </li>
              ))}
              {!a.by_role.length && <li className="px-4 py-3 text-sm text-ink-muted">No one is on this line&apos;s list yet.</li>}
            </ul>
          </Card>
          <Card>
            <CardHeader title="What people did" />
            <ul className="divide-y divide-line">
              {a.kinds.map((k) => (
                <li key={k.kind} className="flex items-baseline justify-between gap-2 px-4 py-3">
                  <span className="text-sm text-ink">{k.label}</span>
                  <span className="text-sm tabular-nums text-ink">{k.uses}</span>
                </li>
              ))}
            </ul>
          </Card>
        </div>
      </div>

      {a.people && (
        <Card>
          <CardHeader title="Coaching view"
            subtitle="Listed by name, not ranked. For the line's owners and admins, to help people get started; not a score."
            actions={<Badge tone="info">Coaching</Badge>} />
          <ul className="divide-y divide-line">
            {a.people.map((p) => (
              <li key={p.display_name} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 px-4 py-3">
                <span className="text-sm font-medium text-ink">{p.display_name}
                  <span className="ml-2 text-xs font-normal text-ink-muted">{ROLE_LABEL[p.role]?.replace(/s$/, "") ?? p.role}</span>
                </span>
                <span className="text-sm text-ink-muted">
                  {p.uses ? `${plural(p.uses, "use")} · helped at ${plural(p.stops_helped, "stop")} · last ${whenLabel(p.last_used_at)}` : "Not used yet"}
                </span>
              </li>
            ))}
            {!a.people.length && <li className="px-4 py-3 text-sm text-ink-muted">No one is on this line&apos;s list yet.</li>}
          </ul>
        </Card>
      )}
      {onView && a.view === "coaching" && (
        <p className="text-xs text-ink-faint">
          <button type="button" className="underline underline-offset-2" onClick={() => onView("team")}>Back to the team view</button>
        </p>
      )}
      <p className="text-xs text-ink-faint">
        A stop counts as handled when someone opened troubleshooting, confirmed or rejected an answer or logged a fix on
        that machine from 10 minutes before it started to 30 minutes after it ended. Source: {a.source}
      </p>
    </div>
  );
}

export function AdoptionControls({ view, days, coaching, onView, onDays }: {
  view: AdoptionView; days: number; coaching: boolean; onView: (v: AdoptionView) => void; onDays: (d: number) => void;
}) {
  return (
    <div className="flex flex-wrap items-end gap-2">
      <label className="text-xs text-ink-muted">
        <span className="mb-1 block">Period</span>
        <Select value={String(days)} onChange={(e) => onDays(Number(e.target.value))}>
          {DAYS.map((d) => <option key={d} value={d}>Last {d} days</option>)}
        </Select>
      </label>
      {coaching && (
        <div role="group" aria-label="View" className="flex gap-1">
          <Button variant={view === "team" ? "primary" : "secondary"} aria-pressed={view === "team"} onClick={() => onView("team")}>Team</Button>
          <Button variant={view === "coaching" ? "primary" : "secondary"} aria-pressed={view === "coaching"} onClick={() => onView("coaching")}>Coaching</Button>
        </div>
      )}
    </div>
  );
}

export function AdoptionPanel({ lineId }: { lineId: string }) {
  const [view, setView] = useState<AdoptionView>("team");
  const [days, setDays] = useState(30);
  const res = useLoad(() => getLineAdoption(lineId, view, days), [lineId, view, days]);
  return (
    <div className="space-y-4">
      <AdoptionControls view={view} days={days} coaching={res.data?.coaching_available ?? false} onView={setView} onDays={setDays} />
      {res.error != null ? <ErrorNotice error={res.error} />
        : !res.data ? <SkeletonRows rows={6} label="Loading adoption" />
          : <AdoptionView a={res.data} onView={setView} />}
    </div>
  );
}
