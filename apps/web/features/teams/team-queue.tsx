"use client";
/** A team's queue (brief 200): unassigned first, then by priority and due. Members take, leads assign, every move is in the ticket's history. */
import Link from "next/link";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Badge, ButtonLink, EmptyState, PageHeader } from "@/components/ui/primitives";
import { Loading } from "@/components/ui/states";
import { ME, useNowMs, useTickets, useToday } from "../tickets/store";
import { useIsAdmin } from "./use-admin";
import { useRoutingConfig } from "./config-store";
import { queueState, teamQueue } from "./logic";
import { QueueItem } from "./queue-item";
import { useEscalationTick, useRoutingActions } from "./use-routing";

export function TeamQueue({ teamId }: { teamId: string }) {
  const { cfg, ready } = useRoutingConfig();
  const { tickets, ready: tReady } = useTickets();
  const admin = useIsAdmin();
  const actions = useRoutingActions();
  const today = useToday();
  const nowMs = useNowMs();
  useEscalationTick();
  const team = cfg.teams.find((x) => x.id === teamId);
  if (!ready || !tReady) return <Loading label="Loading the queue…" />;
  if (!team) return <EmptyState title="That team is not here" body="It may have been removed." action={<ButtonLink href="/tickets/teams" variant="primary">All teams</ButtonLink>} />;
  const items = teamQueue(tickets, team, cfg.teams);
  const lead = cfg.people.find((p) => p.id === team.lead_id);
  const groups = [
    { key: "unassigned", title: "Unassigned", list: items.filter((t) => queueState(t) === "unassigned") },
    { key: "offered", title: "Offered, not accepted", list: items.filter((t) => queueState(t) === "offered") },
    { key: "accepted", title: "In hand", list: items.filter((t) => queueState(t) === "accepted") },
  ];
  const member = team.member_ids.includes(ME.id) || team.lead_id === ME.id;
  return (
    <div className="mx-auto max-w-4xl space-y-4">
      <Breadcrumbs items={[{ label: "Tickets", href: "/tickets" }, { label: "Teams", href: "/tickets/teams" }, { label: team.name }]} />
      <PageHeader title={`${team.name} queue`} description={`${items.length} open${lead ? ` · lead ${lead.name}` : ""}${member ? " · you are on this team" : ""}`}
        actions={<><ButtonLink href="/tickets/teams/workload" size="sm">Workload</ButtonLink><ButtonLink href="/tickets/mine" size="sm">My work</ButtonLink></>} />
      {!items.length && <EmptyState title="Nothing waiting" body={`When a ticket is routed to ${team.name} it shows here, with the reason it landed on you.`} />}
      {groups.filter((g) => g.list.length).map((g) => (
        <section key={g.key} aria-label={g.title} className="space-y-2">
          <h2 className="flex items-center gap-2 text-sm font-semibold text-ink">{g.title} <Badge>{g.list.length}</Badge></h2>
          <ul className="space-y-2">{g.list.map((t) => <QueueItem key={t.id} t={t} cfg={cfg} actions={actions} admin={admin} today={today} nowMs={nowMs} />)}</ul>
        </section>
      ))}
      <p className="text-xs text-ink-muted"><Link className="text-accent-strong hover:underline" href="/tickets">All tickets</Link> · nothing here writes to your CMMS or a PLC.</p>
    </div>
  );
}
