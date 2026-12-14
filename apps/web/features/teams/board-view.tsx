"use client";
/**
 * The shift board (brief 200): open items by team, for a TV or kiosk. Read-only, no login on the screen: the address
 * carries a per-plant token an admin can revoke. Restricted tickets never show here. Refreshes by itself.
 */
import { useEffect, useState } from "react";
import { Badge, EmptyState } from "@/components/ui/primitives";
import { Loading } from "@/components/ui/states";
import { PriorityBadge } from "../tickets/bits";
import { useNowMs, useTickets, useToday } from "../tickets/store";
import { useLink } from "./access-store";
import { useRoutingConfig } from "./config-store";
import { boardGroups, queueState } from "./logic";

const MESSAGE = { expired: "This link has expired.", revoked: "This link was switched off by an admin.", unknown: "This link is not valid." };

export function BoardView({ token }: { token: string }) {
  const { state, ready } = useLink(token);
  const { cfg, ready: cReady } = useRoutingConfig();
  const { tickets, ready: tReady } = useTickets();
  const today = useToday();
  const nowMs = useNowMs();
  const [stamp, setStamp] = useState(0);
  useEffect(() => { const id = window.setInterval(() => setStamp(Date.now()), 30_000); return () => window.clearInterval(id); }, []);
  const shown = stamp || nowMs;
  return (
    <div data-bare-page className="min-h-screen bg-surface-sunken p-4 sm:p-6">
      {!ready || !cReady || !tReady ? <Loading label="Loading the board…" /> : state !== "ok" ? (
        <div className="mx-auto max-w-md pt-16"><EmptyState title="Shift board unavailable" body={MESSAGE[state]} /></div>
      ) : (
        <main aria-label="Shift board" className="mx-auto max-w-[1600px] space-y-4">
          <header className="flex flex-wrap items-baseline justify-between gap-2">
            <h1 className="text-2xl font-semibold text-ink">Shift board</h1>
            <p className="text-sm text-ink-muted">Read-only · updated {shown ? new Date(shown).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : ""}</p>
          </header>
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {boardGroups(tickets, cfg, today).map(({ team, items, unassigned, overdue }) => (
              <section key={team.id} aria-label={`${team.name} board`} className="space-y-2 rounded-lg border border-line bg-surface p-4">
                <h2 className="flex flex-wrap items-center gap-2 text-lg font-semibold text-ink">{team.name} <Badge>{items.length} open</Badge>
                  {unassigned > 0 && <Badge tone="accent">{unassigned} unassigned</Badge>}{overdue > 0 && <Badge tone="danger">{overdue} overdue</Badge>}</h2>
                {!items.length && <p className="text-sm text-ink-muted">Nothing open.</p>}
                <ul className="space-y-1.5">
                  {items.slice(0, 8).map((t) => (
                    <li key={t.id} className="flex flex-wrap items-center gap-2 text-sm text-ink">
                      <PriorityBadge p={t.priority} />
                      <span className="font-medium">{t.number}</span>
                      <span className="[overflow-wrap:anywhere]">{t.title}</span>
                      <span className="text-ink-muted">{t.machine_name ?? ""} · {queueState(t) === "unassigned" ? "unassigned" : t.assignees.map((a) => a.name).join(", ")}</span>
                    </li>
                  ))}
                </ul>
                {items.length > 8 && <p className="text-xs text-ink-muted">…and {items.length - 8} more.</p>}
              </section>
            ))}
          </div>
        </main>
      )}
    </div>
  );
}
