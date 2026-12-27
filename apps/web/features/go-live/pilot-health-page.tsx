"use client";
/** Go live › Pilot health (brief 207, admin only): per pilot plant, days since the last data, open tickets, people
 *  active this week and the KPIs shown. A pilot going quiet is flagged first. Simulated plants are labelled. */
import Link from "next/link";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Card, CardHeader, PageHeader, Stat } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import { getPilotHealth } from "./checklist-api";
import { sortPilots } from "./checklist";

const days = (n: number | null) => (n == null ? "never" : n === 0 ? "today" : `${n} day${n === 1 ? "" : "s"} ago`);

export function PilotHealthPage() {
  const { data, error } = useLoad(getPilotHealth, []);
  const rows = data ? sortPilots(data.pilots) : [];
  const quiet = rows.filter((r) => r.quiet).length;
  return (
    <div className="space-y-4">
      <PageHeader eyebrow={<Link href="/admin/pilots" className="hover:underline">Admin · Pilots</Link>} title="Pilot health"
        description="Is each pilot plant still sending data and being used? Quiet ones come first. For platform admins only."
        actions={!API_CONFIGURED ? <Badge tone="info">Sample data</Badge> : undefined} />
      {error ? <ErrorNotice error={error} /> : !data ? <SkeletonRows rows={4} /> : (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">
            <Stat label="Pilot plants" value={rows.length} />
            <Stat label="Gone quiet" value={quiet} tone={quiet ? "danger" : undefined} hint={quiet ? "No data for 2 days or more" : "All sending data"} />
            <Stat label="Simulated" value={rows.filter((r) => r.simulated).length} hint="Not counted as live" />
          </div>
          <Card aria-label="Pilots">
            <CardHeader title="Pilots" subtitle="First numbers are not trusted until a plant has 5 shifts of data." />
            {rows.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">No live pilot yet.</p> : (
              <ul className="divide-y divide-line">
                {rows.map((r) => (
                  <li key={r.plan_id} data-pilot={r.plant} data-quiet={r.quiet} className="grid gap-2 px-4 py-3 sm:grid-cols-[minmax(0,1.4fr)_repeat(4,minmax(0,1fr))]">
                    <div className="min-w-0">
                      <p className="flex flex-wrap items-center gap-2 text-sm font-medium text-ink">{r.plant} · {r.line}
                        {r.quiet && <Badge tone="danger">Gone quiet</Badge>}
                        {r.simulated && <Badge tone="info">Simulated</Badge>}
                        {r.shifts_with_data < 5 && <Badge tone="neutral">Not yet trusted</Badge>}
                      </p>
                      <p className="text-xs text-ink-muted">{r.tenant}{r.quiet_reason ? ` · ${r.quiet_reason}` : ""}</p>
                    </div>
                    <p className="text-sm"><span className="block text-xs text-ink-muted">Last data</span>{days(r.days_since_data)}</p>
                    <p className="text-sm"><span className="block text-xs text-ink-muted">Open tickets</span>{r.open_tickets}</p>
                    <p className="text-sm"><span className="block text-xs text-ink-muted">People this week</span>{r.people_active_week}</p>
                    <p className="text-sm"><span className="block text-xs text-ink-muted">OEE · downtime this week</span>
                      {r.oee_pct == null ? "no OEE yet" : `${r.oee_pct}%`} · {r.downtime_minutes_week == null ? "none" : `${r.downtime_minutes_week} min ${r.downtime_source ?? ""}`}</p>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </>
      )}
    </div>
  );
}
