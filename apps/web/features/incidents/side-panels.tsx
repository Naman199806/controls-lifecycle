"use client";
import Link from "next/link";
import { Badge, Card, CardHeader, StatusPill, toLifecycleStatus } from "@/components/ui/primitives";
import { formatDuration, partStatusText } from "./logic";
import type { IncidentEvent, IncidentView, Similar } from "./types";
import { PartChip } from "@/components/parts/part-chip";
import { StartSop } from "@/features/sops/embeds/start-sop";

/** The incoming person sees where things stand first. */
export function HandoverCard({ e }: { e: IncidentEvent }) {
  const d = e.data as { from?: string; to?: string };
  return (
    <Card className="border-l-4 border-l-accent px-4 py-3" aria-label="Latest handover">
      <p className="text-xs font-semibold uppercase tracking-wide text-accent-strong">Handover · {d.from} → {d.to}</p>
      <p className="mt-1 whitespace-pre-line text-sm text-ink">{e.text}</p>
      <p className="mt-1 text-xs text-ink-faint">
        {new Date(e.ts).toLocaleString([], { hour: "2-digit", minute: "2-digit", day: "numeric", month: "short" })}
        {e.backdated && " · backdated"}
      </p>
    </Card>
  );
}

export function FactsCard({ view, downtime }: { view: IncidentView; downtime: number }) {
  const t = view.tries;
  return (
    <Card className="px-4 py-3" aria-label="Facts">
      <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
        <div>
          <dt className="text-xs text-ink-muted">{view.status === "resolved" || view.status === "closed" ? "Total downtime" : "Down for"}</dt>
          <dd className="text-lg font-semibold tabular-nums text-ink">{formatDuration(downtime)}</dd>
        </div>
        <div>
          <dt className="text-xs text-ink-muted">Tries</dt>
          <dd className="tabular-nums text-ink"><span className="font-semibold text-success">{t.worked}</span> worked · <span className="font-semibold text-danger">{t.did_not_work}</span> didn&apos;t · {t.partial} partly</dd>
        </div>
        <div>
          <dt className="text-xs text-ink-muted">People involved</dt>
          <dd className="text-ink">{view.people.length ? view.people.map((p) => p.is_you ? "You" : p.name ?? "Someone").join(", ") : "—"}</dd>
        </div>
        <div>
          <dt className="text-xs text-ink-muted">Events</dt>
          <dd className="font-semibold tabular-nums text-ink">{view.events.length}</dd>
        </div>
      </dl>
      {view.machine_id && view.fault_code && <StartSop machineId={view.machine_id} faultCode={view.fault_code} className="mt-3 border-t border-line pt-3" />}
    </Card>
  );
}

export function PartsCard({ parts }: { parts: IncidentView["parts"] }) {
  if (!parts.length) return null;
  return (
    <Card aria-label="Parts used">
      <CardHeader title="Parts used" subtitle="Lifecycle from the catalog, with its source; stock from your storerooms" />
      <ul className="divide-y divide-line">
        {parts.map((p) => (
          <li key={p.event_id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2 text-sm">
            <span><PartChip catalog={p.series ? `${p.catalog}/${p.series}` : p.catalog} /> <span className="text-ink-muted">× {p.qty}</span></span>
            <span className="flex items-center gap-2">
              <StatusPill status={toLifecycleStatus(p.lifecycle_status)} />
              <span className="text-xs text-ink-muted">{partStatusText(p)}</span>
              {p.lifecycle_source && <a href={p.lifecycle_source} target="_blank" rel="noreferrer" className="text-xs text-ink-muted underline">source</a>}
            </span>
          </li>
        ))}
      </ul>
    </Card>
  );
}

/** Resolved incidents like this one: same machine, same model, same fault code or similar words. */
export function SeenBefore({ items, title = "Seen before" }: { items: Similar[]; title?: string }) {
  return (
    <Card aria-label={title}>
      <CardHeader title={title} subtitle="Resolved incidents like this one, and what fixed them" />
      {items.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">Nothing similar resolved yet.</p> : (
        <ul className="divide-y divide-line">
          {items.map((s) => (
            <li key={s.incident.id} className="px-4 py-2">
              <Link href={s.incident.href} className="text-sm font-semibold text-ink hover:underline">{s.incident.title}</Link>
              {s.incident.fix_text && <p className="text-sm text-ink"><span className="text-ink-muted">Fixed by: </span>{s.incident.fix_text}</p>}
              <div className="mt-1 flex flex-wrap gap-1">
                {s.reasons.map((r) => <Badge key={r} tone="neutral">{r}</Badge>)}
                {s.incident.resolved_at && <span className="text-xs text-ink-faint">{new Date(s.incident.resolved_at).toLocaleDateString()}</span>}
              </div>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
