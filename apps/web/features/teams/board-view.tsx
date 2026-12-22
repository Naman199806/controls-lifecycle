"use client";
/**
 * The shift board (brief 200): open items by team, for a TV or kiosk. Read-only, no login on the screen: the address
 * carries a per-plant token an admin can revoke. Restricted tickets never show here. Refreshes by itself.
 */
import { BarePage } from "@/components/shell/bare-page";
import { useEffect, useState } from "react";
import { Badge, EmptyState } from "@/components/ui/primitives";
import { Loading } from "@/components/ui/states";
import { PriorityBadge } from "../tickets/bits";
import { useNowMs, useTickets, useToday } from "../tickets/store";
import { useLink } from "./access-store";
import { useRoutingConfig } from "./config-store";
import { boardGroups, queueState } from "./logic";
import { SERVER_MODE } from "../tickets/server-store";
import { usePublicBoard } from "./server-teams";

const MESSAGE = { expired: "This link has expired.", revoked: "This link was switched off by an admin.", unknown: "This link is not valid." };

const PRIORITY_ORDER = { urgent: 0, high: 1, normal: 2, low: 3 } as const;

/** Signed in: the board comes from the server by token (no login), so the screen in the hall needs no account. */
function ServerBoardView({ token }: { token: string }) {
  const b = usePublicBoard(token);
  return (
    <div data-bare-page className="min-h-screen bg-surface-sunken p-4 sm:p-6"><BarePage />
      {b.state === "loading" ? <Loading label="Loading the board…" /> : b.state === "gone" ? (
        <div className="mx-auto max-w-md pt-16"><EmptyState title="Shift board unavailable" body="This link is not valid, has expired or was switched off by an admin." /></div>
      ) : (
        <main aria-label="Shift board" className="mx-auto max-w-[1600px] space-y-4">
          <header className="flex flex-wrap items-baseline justify-between gap-2">
            <h1 className="text-2xl font-semibold text-ink">Shift board</h1>
            <p className="text-sm text-ink-muted">Read-only · refreshes by itself</p>
          </header>
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {b.groups.map(({ team, items, unassigned }) => (
              <section key={team} aria-label={`${team} board`} className="space-y-2 rounded-lg border border-line bg-surface p-4">
                <h2 className="flex flex-wrap items-center gap-2 text-lg font-semibold text-ink">{team} <Badge>{items.length} open</Badge>{unassigned > 0 && <Badge tone="accent">{unassigned} unassigned</Badge>}</h2>
                <ul className="space-y-1.5">
                  {[...items].sort((a, c) => PRIORITY_ORDER[a.priority] - PRIORITY_ORDER[c.priority] || a.number - c.number).slice(0, 8).map((t) => (
                    <li key={t.id} className="flex flex-wrap items-center gap-2 text-sm text-ink">
                      <PriorityBadge p={t.priority} /><span className="font-medium">#{t.number}</span><span className="[overflow-wrap:anywhere]">{t.title}</span>
                      <span className="text-ink-muted">{t.machine ?? ""} · {t.assignees || "unassigned"}</span>
                    </li>
                  ))}
                </ul>
                {items.length > 8 && <p className="text-xs text-ink-muted">…and {items.length - 8} more.</p>}
              </section>
            ))}
            {b.groups.length === 0 && <p className="text-sm text-ink-muted">Nothing open.</p>}
          </div>
        </main>
      )}
    </div>
  );
}

export function BoardView({ token }: { token: string }) {
  return SERVER_MODE ? <ServerBoardView token={token} /> : <LocalBoardView token={token} />;
}

function LocalBoardView({ token }: { token: string }) {
  const { state, ready } = useLink(token);
  const { cfg, ready: cReady } = useRoutingConfig();
  const { tickets, ready: tReady } = useTickets();
  const today = useToday();
  const nowMs = useNowMs();
  const [stamp, setStamp] = useState(0);
  useEffect(() => { const id = window.setInterval(() => setStamp(Date.now()), 30_000); return () => window.clearInterval(id); }, []);
  const shown = stamp || nowMs;
  return (
    <div data-bare-page className="min-h-screen bg-surface-sunken p-4 sm:p-6"><BarePage />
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
