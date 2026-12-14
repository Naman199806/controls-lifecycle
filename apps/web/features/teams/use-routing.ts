"use client";
/**
 * The people-facing routing actions as one hook (brief 200): take, accept, hand back, reassign, hand off, release a
 * sign-off, and the escalation tick. Each runs the pure rule from action-routing on the stored ticket, saves it, and
 * tells the people involved in the app. Rule breaks come back as a message, never a thrown error.
 */
import { useCallback, useEffect } from "react";
import { accept as acceptRule, escalate, handBack as handBackRule, handOff as handOffRule, reassign as reassignRule, releaseSignoff as releaseRule, RoutingError, take as takeRule, type Ctx, type HandOff } from "../action-routing/actions";
import type { Notice } from "../tickets/logic";
import { ME, mutateTicket, pushNotices, readAllTickets } from "../tickets/store";
import type { Person, Ticket } from "../tickets/types";
import { useRoutingConfig } from "./config-store";
import { useIsAdmin } from "./use-admin";
import { SERVER_MODE } from "../tickets/server-store";
import { useServerRoutingActions } from "./server-teams";

const uid = () => crypto.randomUUID();

export interface RoutingActions {
  take: (t: Ticket) => string | null;
  accept: (t: Ticket) => string | null;
  handBack: (t: Ticket, reason: string) => string | null;
  reassign: (t: Ticket, to: Person, reason: string) => string | null;
  handOff: (t: Ticket, h: HandOff) => string | null;
  release: (t: Ticket, signoffId: string) => string | null;
}

function notice(t: Ticket, to: Person | null | undefined, text: string, at: Date): Notice[] {
  return to && to.id !== ME.id ? [{ id: uid(), ticket_id: t.id, number: t.number, title: t.title, to: to.id, at: at.toISOString(), text, read: false }] : [];
}

const leadOf = (cfg: { teams: { id: string; lead_id: string | null }[]; people: Person[] }, t: Ticket): Person | null => {
  const id = cfg.teams.find((x) => x.id === t.routing?.team_id)?.lead_id;
  return id ? cfg.people.find((p) => p.id === id) ?? null : null;
};

export function useRoutingActions(): RoutingActions {
  // Signed in the server applies the rule and writes the history; the screen shows its answer.
  // eslint-disable-next-line react-hooks/rules-of-hooks
  if (SERVER_MODE) return useServerRoutingActions();
  // eslint-disable-next-line react-hooks/rules-of-hooks
  return useLocalRoutingActions();
}

function useLocalRoutingActions(): RoutingActions {
  const admin = useIsAdmin();
  const { cfg } = useRoutingConfig();
  const run = useCallback((t: Ticket, fn: (t: Ticket, c: Ctx) => Ticket, tell?: (after: Ticket, at: Date) => Notice[]): string | null => {
    const at = new Date();
    const c: Ctx = { by: ME, at, cfg, newId: uid, admin };
    try {
      let after: Ticket | null = null;
      mutateTicket(t.id, (cur) => (after = fn(cur, c)));
      if (after && tell) pushNotices(tell(after, at));
      return null;
    } catch (e) {
      if (e instanceof RoutingError) return e.message;
      if (e instanceof Error) return e.message;
      return "That did not work.";
    }
  }, [cfg, admin]);

  return {
    take: (t) => run(t, takeRule),
    accept: (t) => run(t, acceptRule),
    handBack: (t, reason) => run(t, (x, c) => handBackRule(x, reason, c), (a, at) => notice(a, a.assignees[0], `Handed back to you: ${a.routing?.reason ?? ""}`, at)),
    reassign: (t, to, reason) => run(t, (x, c) => reassignRule(x, to, reason, c), (a, at) => notice(a, to, `Assigned to you: ${a.title}`, at)),
    handOff: (t, h) => run(t, (x, c) => handOffRule(x, h, c), (a, at) => notice(a, a.assignees[0] ?? leadOf(cfg, a), a.routing?.reason ?? "New item", at)),
    release: (t, id) => run(t, (x, c) => releaseRule(x, id, c)),
  };
}

/**
 * Escalate everything that is due, now and every minute while a team page is open. Tells the person it climbed to in
 * the inbox. Nothing is sent outside the app from here.
 */
export function useEscalationTick(): void {
  const { cfg, ready } = useRoutingConfig();
  useEffect(() => {
    if (!ready || SERVER_MODE) return; // signed in, the worker escalates every minute (services/worker jobs_escalation)
    const tick = () => {
      const at = new Date();
      const c: Ctx = { by: ME, at, cfg, newId: uid };
      for (const t of readAllTickets()) {
        const { ticket, step } = escalate(t, c);
        if (!step) continue;
        mutateTicket(t.id, () => ticket);
        pushNotices(notice(ticket, step.to, `Escalated to you, not accepted in time: ${t.number} ${t.title}`, at));
      }
    };
    tick();
    const id = window.setInterval(tick, 60_000);
    return () => window.clearInterval(id);
  }, [cfg, ready]);
}
