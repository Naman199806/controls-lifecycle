"use client";
/** Teams (brief 200): every team's open items at a glance, with links to queues, workload, the shift board and settings. */
import Link from "next/link";
import { Badge, ButtonLink, Card, PageHeader } from "@/components/ui/primitives";
import { Loading } from "@/components/ui/states";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ME, useTickets, useToday } from "../tickets/store";
import { useRoutingConfig } from "./config-store";
import { boardGroups } from "./logic";
import { useEscalationTick } from "./use-routing";

export function TeamsIndex() {
  const { cfg, ready } = useRoutingConfig();
  const { tickets, ready: tReady } = useTickets();
  const today = useToday();
  useEscalationTick();
  if (!ready || !tReady) return <Loading label="Loading teams…" />;
  const groups = boardGroups(tickets, cfg, today);
  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <Breadcrumbs items={[{ label: "Tickets", href: "/tickets" }, { label: "Teams" }]} />
      <PageHeader title="Teams" description="Role decides what you see. Team decides what lands on you. Every ticket is routed by fixed rules to a team and a person, and the reason is on the ticket."
        actions={<><ButtonLink href="/tickets/mine" size="sm">My work</ButtonLink><ButtonLink href="/tickets/teams/workload" size="sm">Workload</ButtonLink><ButtonLink href="/tickets/teams/settings" size="sm">Routing and settings</ButtonLink></>} />
      <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3" aria-label="Teams">
        {groups.map(({ team, items, unassigned, overdue }) => {
          const mine = team.member_ids.includes(ME.id) || team.lead_id === ME.id;
          return (
            <li key={team.id}>
              <Card className="h-full space-y-2 p-4">
                <div className="flex items-center justify-between gap-2">
                  <Link href={`/tickets/teams/${encodeURIComponent(team.id)}`} className="text-base font-semibold text-ink hover:underline">{team.name}</Link>
                  {mine && <Badge tone="accent">Your team</Badge>}
                </div>
                <p className="text-sm text-ink-muted">{items.length} open · {unassigned} unassigned · {overdue} overdue</p>
                <p className="text-xs text-ink-muted">{team.member_ids.length} {team.member_ids.length === 1 ? "member" : "members"}{team.lead_id ? ` · lead ${cfg.people.find((p) => p.id === team.lead_id)?.name ?? ""}` : " · no lead yet"}</p>
              </Card>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
