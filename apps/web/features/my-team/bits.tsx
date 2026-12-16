"use client";
/** Small pieces shared by the manager views (brief 226). */
import Link from "next/link";
import { Badge } from "@/components/ui/primitives";
import { goalsText, HEALTH_TEXT, kpiText } from "./logic";
import type { DepartmentRollup, GoalCounts, PersonRow } from "./types";

export const personHref = (id: string) => `/team/${encodeURIComponent(id)}`;
export const departmentHref = (id: string, plant?: string) => `/departments/${encodeURIComponent(id)}${plant ? `?plant=${encodeURIComponent(plant)}` : ""}`;
export const projectHref = (id: string) => `/projects/${encodeURIComponent(id)}`;

export function Goals({ counts }: { counts: GoalCounts }) {
  if (counts.on_track + counts.at_risk + counts.off_track === 0) return <span className="text-ink-faint">No goals</span>;
  return (
    <span className="flex flex-wrap gap-1" title={goalsText(counts)}>
      {counts.on_track > 0 && <Badge tone="success">{counts.on_track} on track</Badge>}
      {counts.at_risk > 0 && <Badge tone="accent">{counts.at_risk} at risk</Badge>}
      {counts.off_track > 0 && <Badge tone="danger">{counts.off_track} off track</Badge>}
    </span>
  );
}

export function Health({ health }: { health: string | null }) {
  if (!health) return <span className="text-ink-faint">No update</span>;
  return <Badge tone={health === "off_track" ? "danger" : health === "at_risk" ? "accent" : "success"}>{HEALTH_TEXT[health]}</Badge>;
}

export function Kpis({ kpis }: { kpis: PersonRow["kpis"] }) {
  if (!kpis.length) return <span className="text-ink-faint">None yet</span>;
  return <ul className="space-y-0.5">{kpis.map((k) => <li key={k.key} title={k.feed_hint || undefined} className="whitespace-nowrap">{kpiText(k)}</li>)}</ul>;
}

/** One card per department: compares departments, never people. */
export function DepartmentCards({ departments, plant }: { departments: DepartmentRollup[]; plant?: string }) {
  return (
    <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
      {departments.map((d) => (
        <li key={d.id} data-testid="department-card" className="rounded-lg border border-line bg-surface p-4 text-sm shadow-card">
          <Link href={departmentHref(d.id, plant)} className="inline-flex min-h-11 items-center font-semibold text-ink underline md:min-h-0">{d.name}</Link>
          <p className="text-xs text-ink-muted">{d.people} {d.people === 1 ? "person" : "people"} · {d.slips} slipping</p>
          <div className="mt-2"><Goals counts={d.goals} /></div>
          <ul className="mt-2 space-y-0.5 text-xs text-ink-muted">
            {d.kpis.map((k) => (
              <li key={k.key}><span className="font-medium text-ink">{k.name}</span>: {k.owners} owner{k.owners === 1 ? "" : "s"}
                {k.worsening > 0 && <span className="text-danger">, {k.worsening} worsening</span>}
                {k.no_data > 0 && <span>, {k.no_data} with no data yet</span>}</li>
            ))}
          </ul>
        </li>
      ))}
    </ul>
  );
}
