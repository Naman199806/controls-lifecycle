"use client";
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, ButtonLink, Card, EmptyState, Input, cx } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { listIncidents, openActionItems, searchResolved } from "./api";
import { STATUS_STYLE, formatDuration, newIncidentHref, sortIncidents } from "./logic";
import { SeenBefore } from "./side-panels";
import type { ActionItem, Incident, IncidentStatus, Similar } from "./types";

const TABS: Array<{ key: string; label: string; status: IncidentStatus[] }> = [
  { key: "active", label: "Open", status: ["open", "monitoring"] },
  { key: "done", label: "Resolved and closed", status: ["resolved", "closed"] },
];

function since(i: Incident): string {
  const end = i.resolved_at ?? i.closed_at;
  const secs = ((end ? Date.parse(end) : Date.now()) - Date.parse(i.started_at)) / 1000;
  return end ? `down ${formatDuration(secs)}` : `down for ${formatDuration(secs)}`;
}

function Row({ i }: { i: Incident }) {
  const s = STATUS_STYLE[i.status];
  return (
    <li>
      <Link href={i.href} className="block px-4 py-3 hover:bg-surface-sunken focus:outline-none focus:ring-2 focus:ring-inset focus:ring-accent">
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge tone={s.tone}>{s.label}</Badge>
          <Badge tone={i.severity <= 1 ? "danger" : "neutral"}>Sev {i.severity}</Badge>
          {i.fault_code && <span className="font-mono text-xs text-ink-muted">{i.fault_code}</span>}
        </div>
        <p className="mt-1 text-sm font-semibold text-ink">{i.title}</p>
        <p className="text-xs text-ink-muted">
          {[i.machine_name, i.line_name].filter(Boolean).join(" · ") || "No machine set"} · {since(i)}
        </p>
      </Link>
    </li>
  );
}

/** Open action items from incidents: the dashboard tile and the machine page block (see PR integration notes). */
export function OpenActionItems({ machineId, limit = 5 }: { machineId?: string; limit?: number }) {
  const { data, error } = useLoad(() => openActionItems(machineId), [machineId]);
  if (error != null) return <ErrorNotice error={error} />;
  if (!data) return <SkeletonRows rows={2} label="Loading action items" />;
  const items: ActionItem[] = data.slice(0, limit);
  return (
    <Card aria-label="Open incident action items">
      <div className="border-b border-line px-4 py-3"><h2 className="text-sm font-semibold text-ink">Open incident action items</h2></div>
      {items.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">Nothing open.</p> : (
        <ul className="divide-y divide-line">
          {items.map((a) => (
            <li key={a.id} className="px-4 py-2 text-sm">
              <Link href={a.incident_href} className="font-medium text-ink hover:underline">{a.title}</Link>
              <p className="text-xs text-ink-muted">{a.kind} · {a.due_on ? `due ${a.due_on}` : "no due date"} · {a.incident_title}</p>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export function IncidentList() {
  const [tab, setTab] = useState(TABS[0]);
  const [q, setQ] = useState("");
  const [found, setFound] = useState<Similar[] | null>(null);
  const [searchError, setSearchError] = useState<unknown>(null);
  const { data, error } = useLoad(() => listIncidents({ status: tab.status }), [tab.key]);

  async function search() {
    setSearchError(null);
    if (!q.trim()) { setFound(null); return; }
    try { setFound(await searchResolved(q.trim())); } catch (e) { setSearchError(e); }
  }

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_24rem]">
      <div className="min-w-0 space-y-3">
        <div role="tablist" aria-label="Incidents" className="flex gap-1">
          {TABS.map((t) => (
            <button key={t.key} role="tab" type="button" aria-selected={tab.key === t.key} onClick={() => setTab(t)}
              className={cx("h-10 rounded-md px-3 text-sm font-medium focus:outline-none focus:ring-2 focus:ring-accent",
                tab.key === t.key ? "bg-accent-soft text-accent-strong" : "text-ink-muted hover:bg-surface-sunken")}>
              {t.label}
            </button>
          ))}
        </div>
        {error != null ? <ErrorNotice error={error} />
          : !data ? <SkeletonRows rows={5} label="Loading incidents" />
            : data.items.length === 0 ? (
              <EmptyState title={tab.key === "active" ? "No open incidents" : "No resolved incidents yet"}
                body="An incident is one shared record of a breakdown: every check, try, part and handover, with a summary anyone can read in 30 seconds."
                action={<ButtonLink href={newIncidentHref()} variant="primary">New incident</ButtonLink>} />
            ) : (
              <Card><ul className="divide-y divide-line">{sortIncidents(data.items).map((i) => <Row key={i.id} i={i} />)}</ul></Card>
            )}
      </div>
      <div className="space-y-3">
        <Card className="px-4 py-3">
          <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); void search(); }} role="search">
            <label htmlFor="incident-search" className="sr-only">Search resolved incidents</label>
            <Input id="incident-search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search what fixed it before, e.g. worn cam" />
            <Button type="submit">Search</Button>
          </form>
        </Card>
        {searchError != null && <ErrorNotice error={searchError} />}
        {found && <SeenBefore items={found} title="Search results" />}
      </div>
    </div>
  );
}
