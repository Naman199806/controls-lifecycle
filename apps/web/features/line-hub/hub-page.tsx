"use client";
/** Line › Line main (brief 121): the line's one official place. Released guides, SOPs, drawings, FMEAs, settings,
 *  contacts and PM notes, each with who approved it and why; who owns the line and who is covering today; what
 *  changed this week; change requests waiting for review. Everyone on the line reads it at any hour. */
import { MakeSopCard } from "@/features/sop-from-fix/make-sop-card";
import Link from "next/link";
import { Suspense, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, ButtonLink, Card, CardHeader, EmptyState, Input, Select, Stat } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getHub, listChangeRequests, listMain } from "./api";
import { KINDS, KIND_LABEL, ROLE_LABEL, awayLabel, diffSummary, routingLine, shortDate, whenLabel } from "./logic";
import { CrStatusBadge, LineHubFrame } from "./shared";
import type { Hub, HubKind } from "./types";

const enc = encodeURIComponent;

function StewardsCard({ hub, lineId }: { hub: Hub; lineId: string }) {
  const st = hub.stewards;
  return (
    <Card aria-label="Stewards">
      <CardHeader title="Who looks after this line" subtitle={st.ask ? `Questions go to ${st.ask.display_name} today` : "Nobody can answer questions today"}
        actions={<ButtonLink href={`/lines/${enc(lineId)}/hub/stewards`} size="sm">Stewards and away</ButtonLink>} />
      {hub.covering_note && (
        <p role="status" className="mx-4 mb-2 rounded-md bg-info-soft px-3 py-2 text-sm text-info">{hub.covering_note}</p>
      )}
      {st.warnings.map((w) => <p key={w} className="mx-4 mb-2 rounded-md bg-accent-soft px-3 py-2 text-sm text-accent-strong">{w}</p>)}
      {st.stewards.length === 0 ? (
        <p className="px-4 pb-3 text-sm text-ink-muted">No stewards yet. Name an owner and a backup so the line never waits on one person.</p>
      ) : (
        <ul className="divide-y divide-line">
          {st.stewards.map((s) => (
            <li key={s.user_id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5">
              <span className="text-sm font-medium text-ink">{s.display_name}</span>
              <span className="flex flex-wrap items-center gap-1.5">
                <Badge tone={s.role === "owner" ? "accent" : "neutral"}>{ROLE_LABEL[s.role]}</Badge>
                {s.safety_reviewer && <Badge tone="info">Safety reviewer</Badge>}
                {awayLabel(s) && <Badge tone={s.away_today ? "danger" : "neutral"}>{awayLabel(s)}</Badge>}
                {hub.stewards.covering?.user_id === s.user_id && <Badge tone="success">Covering</Badge>}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function MainList({ lineId }: { lineId: string }) {
  const [q, setQ] = useState("");
  const [kind, setKind] = useState<HubKind | "">("");
  const res = useLoad(() => listMain(lineId, q, kind), [lineId, q, kind]);
  return (
    <Card aria-label="Line main">
      <CardHeader title="Line main" subtitle="Official, versioned, readable by everyone on the line at any hour"
        actions={<Badge tone="success">Approved content</Badge>} />
      <div className="flex flex-col gap-2 px-4 pb-3 sm:flex-row">
        <Input aria-label="Search line main" placeholder="Search guides, SOPs, settings…" value={q} onChange={(e) => setQ(e.target.value)} />
        <Select aria-label="Kind" value={kind} onChange={(e) => setKind(e.target.value as HubKind | "")} className="sm:w-56">
          <option value="">All kinds</option>
          {KINDS.map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}
        </Select>
      </div>
      {res.error != null ? <ErrorNotice error={res.error} className="mx-4 mb-3" /> : !res.data ? <SkeletonRows rows={4} label="Loading line main" /> :
        res.data.length === 0 ? (
          <EmptyState title={q || kind ? "Nothing in line main matches" : "Line main is empty"}
            body="Draft a guide in your workspace and publish it to the line: a steward reviews it and it lands here."
            action={<ButtonLink href="/workspace" variant="primary">Open my workspace</ButtonLink>} />
        ) : (
          <ul className="divide-y divide-line" aria-label="Line main items">
            {res.data.map((m) => (
              <li key={m.id}>
                <Link href={`/lines/${enc(lineId)}/hub/${enc(m.id)}`} className="flex min-h-[48px] flex-col gap-1 px-4 py-2.5 hover:bg-surface-sunken focus-visible:outline-2 focus-visible:outline-accent sm:flex-row sm:items-center sm:justify-between">
                  <span>
                    <span className="block text-sm font-medium text-ink">{m.title}</span>
                    <span className="block text-xs text-ink-muted">{KIND_LABEL[m.kind]}{m.machine_name ? ` · ${m.machine_name}` : ""}</span>
                  </span>
                  <span className="flex items-center gap-2 text-xs text-ink-muted">
                    <Badge>Rev {m.label}</Badge>
                    <span>Approved by {m.approver_name ?? "—"}{m.released_at ? ` · ${shortDate(m.released_at)}` : ""}</span>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
    </Card>
  );
}

function Requests({ lineId, tick }: { lineId: string; tick: number }) {
  const res = useLoad(() => listChangeRequests(lineId), [lineId, tick]);
  const open = (res.data ?? []).filter((c) => ["open", "changes_requested", "approved"].includes(c.status));
  return (
    <Card aria-label="Change requests">
      <CardHeader title="Waiting for review" subtitle="Changes to line main need a named approver" />
      {res.error != null ? <ErrorNotice error={res.error} className="mx-4 mb-3" /> : !res.data ? <SkeletonRows rows={2} /> :
        open.length === 0 ? <p className="px-4 pb-3 text-sm text-ink-muted">Nothing waiting. Publish from your workspace, or suggest an edit on any item.</p> : (
          <ul className="divide-y divide-line">
            {open.map((c) => (
              <li key={c.id}>
                <Link href={`/lines/${enc(lineId)}/hub/changes/${enc(c.id)}`} className="block px-4 py-2.5 hover:bg-surface-sunken">
                  <span className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-sm font-medium text-ink">{c.title}</span>
                    <span className="flex gap-1.5">{c.safety && <Badge tone="danger">Touches safety</Badge>}<CrStatusBadge status={c.status} /></span>
                  </span>
                  <span className="block text-xs text-ink-muted">{c.author_name} · {diffSummary(c.diff_summary)} · {routingLine(c)}</span>
                </Link>
              </li>
            ))}
          </ul>
        )}
    </Card>
  );
}

function ActivityFeed({ hub }: { hub: Hub }) {
  return (
    <Card aria-label="This week on the line">
      <CardHeader title="This week on the line" subtitle="What changed in line main and who approved it" />
      {hub.activity.length === 0 ? <p className="px-4 pb-3 text-sm text-ink-muted">No changes to line main in the last 7 days.</p> : (
        <ol className="divide-y divide-line">
          {hub.activity.map((a) => (
            <li key={a.change_request_id} className="px-4 py-2.5">
              <p className="text-sm text-ink">{a.item_titles.join(", ")}</p>
              <p className="text-xs text-ink-muted">
                {a.source === "floor_suggestion" ? "Suggested from the floor by " : "Published by "}{a.author_name} · approved by {a.approver_name}
                {a.covering_for ? ` (covering for ${a.covering_for})` : ""} · {whenLabel(a.merged_at)}
              </p>
              <p className="text-xs text-ink-faint">Why: {a.reason}</p>
            </li>
          ))}
        </ol>
      )}
    </Card>
  );
}

function HubBody({ lineId, tick }: { lineId: string; tick: number }) {
  const res = useLoad(() => getHub(lineId), [lineId, tick]);
  if (res.error != null) return <ErrorNotice error={res.error} />;
  if (!res.data) return <SkeletonRows rows={6} label="Loading line hub" />;
  const hub = res.data;
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Stat label="In line main" value={hub.main_count} hint="released items" tone="accent" />
        <Stat label="Waiting for review" value={hub.open_change_requests} hint={hub.waiting_on_me ? `${hub.waiting_on_me} for you` : "none for you"} />
        <Stat label="Changed this week" value={hub.activity.length} hint="merged change requests" />
        <Stat label="Covering today" value={hub.stewards.covering?.display_name ?? hub.stewards.ask?.display_name ?? "—"} hint={hub.stewards.covering ? "owner away" : "owner"} />
      </div>
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_380px]">
        <div className="space-y-4">
          <MakeSopCard lineId={lineId} />
          <MainList lineId={lineId} />
          <Requests lineId={lineId} tick={tick} />
        </div>
        <div className="space-y-4">
          <StewardsCard hub={hub} lineId={lineId} />
          <ActivityFeed hub={hub} />
        </div>
      </div>
    </div>
  );
}

function Inner() {
  const [tick, setTick] = useState(0);
  return (
    <LineHubFrame title="Line main" onViewer={() => setTick((t) => t + 1)}
      description="The line's official knowledge. Engineers draft in their own workspace and publish here through review, so nothing waits on one person."
      actions={<ButtonLink href="/workspace" variant="primary">My workspace</ButtonLink>}>
      {(lineId) => <HubBody lineId={lineId} tick={tick} />}
    </LineHubFrame>
  );
}

export default function LineHubPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Inner /></Suspense>;
}
