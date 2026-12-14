"use client";
/** Workload (brief 200): open items per person and team per shift. A lead or admin can rebalance: Racklore suggests the moves, a person applies them, with a reason in the history. */
import { useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Badge, Button, Card, CardHeader, EmptyState, PageHeader, Table, Td, Th } from "@/components/ui/primitives";
import { Loading } from "@/components/ui/states";
import { canAssign } from "../action-routing/actions";
import { ME, useTickets, useToday } from "../tickets/store";
import { useRoutingConfig } from "./config-store";
import { rebalance, workload } from "./logic";
import { useIsAdmin } from "./use-admin";
import { useRoutingActions } from "./use-routing";

export function WorkloadView() {
  const { cfg, ready } = useRoutingConfig();
  const { tickets, ready: tReady } = useTickets();
  const today = useToday();
  const admin = useIsAdmin();
  const actions = useRoutingActions();
  const [msg, setMsg] = useState("");
  if (!ready || !tReady) return <Loading label="Loading workload…" />;
  const rows = workload(tickets, cfg, today);
  const shiftLabel = (id: string) => (id === "*" ? "Any shift" : cfg.shifts.find((s) => s.id === id)?.label ?? id);
  const apply = (teamName: string, moves: ReturnType<typeof rebalance>) => {
    let err: string | null = null;
    for (const m of moves) err = actions.reassign(m.ticket, m.to, `Rebalanced: ${m.from.name.split(" ")[0]} had more open items than ${m.to.name.split(" ")[0]}`) ?? err;
    setMsg(err ?? `${teamName}: moved ${moves.length} ${moves.length === 1 ? "item" : "items"}. Each move is in the ticket's history.`);
  };
  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <Breadcrumbs items={[{ label: "Tickets", href: "/tickets" }, { label: "Teams", href: "/tickets/teams" }, { label: "Workload" }]} />
      <PageHeader title="Workload" description="Open items per person, per team and shift. Items nobody holds are listed as Unassigned." />
      {msg && <p role="status" className="rounded-md bg-accent-soft px-3 py-2 text-sm text-ink">{msg}</p>}
      {!rows.length && <EmptyState title="No open items" body="When tickets are routed, who holds how many shows here." />}
      {cfg.teams.map((team) => {
        const mine = rows.filter((r) => r.team_id === team.id);
        if (!mine.length) return null;
        const moves = canAssign(team, ME, admin) ? rebalance(tickets, team, cfg) : [];
        return (
          <Card key={team.id}>
            <CardHeader title={team.name} subtitle={`${mine.reduce((a, r) => a + r.open, 0)} open`}
              actions={moves.length ? <Button size="sm" variant="primary" onClick={() => apply(team.name, moves)}>Rebalance ({moves.length})</Button> : undefined} />
            <Table aria-label={`${team.name} workload`}>
              <thead><tr><Th>Person</Th><Th>Shift</Th><Th>Open</Th><Th>Overdue</Th><Th>High or urgent</Th></tr></thead>
              <tbody>
                {mine.map((r) => (
                  <tr key={`${r.shift_id}-${r.person?.id ?? "none"}`}>
                    <Td>{r.person ? r.person.name : <Badge tone="accent">Unassigned</Badge>}</Td><Td>{shiftLabel(r.shift_id)}</Td><Td>{r.open}</Td><Td>{r.overdue}</Td><Td>{r.high}</Td>
                  </tr>
                ))}
              </tbody>
            </Table>
            {moves.length > 0 && <ul className="space-y-1 border-t border-line px-4 py-3 text-sm text-ink-muted" aria-label={`Suggested moves for ${team.name}`}>
              {moves.map((m) => <li key={m.ticket.id}>{m.ticket.number} {m.ticket.title}: {m.from.name} → {m.to.name}</li>)}
            </ul>}
          </Card>
        );
      })}
    </div>
  );
}
