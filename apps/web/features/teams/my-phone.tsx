"use client";
/**
 * My work, built for a phone at 390px (brief 200): what I hold, then what my teams have not taken, with big buttons.
 * The last list is kept on the device, so with no signal the page still reads (marked as a saved copy).
 */
import Link from "next/link";
import { useEffect, useMemo, useSyncExternalStore } from "react";
import { Badge, ButtonLink, EmptyState } from "@/components/ui/primitives";
import { Loading } from "@/components/ui/states";
import { ME, useNowMs, useTickets, useToday } from "../tickets/store";
import type { Ticket } from "../tickets/types";
import { useRoutingConfig } from "./config-store";
import { myTeamWork } from "./logic";
import { QueueItem } from "./queue-item";
import { useIsAdmin } from "./use-admin";
import { useEscalationTick, useRoutingActions } from "./use-routing";
import { formatDate } from "@/lib/i18n";
import { useT } from "@/lib/i18n/use-locale";

const CACHE = "racklore.mine.cache.v1";
interface Snapshot { at: string; mine: Ticket[]; open: Ticket[] }
const onlineSub = (cb: () => void) => { window.addEventListener("online", cb); window.addEventListener("offline", cb); return () => { window.removeEventListener("online", cb); window.removeEventListener("offline", cb); }; };
const useOnline = () => useSyncExternalStore(onlineSub, () => navigator.onLine, () => true);
const cacheSub = (cb: () => void) => { window.addEventListener("storage", cb); return () => window.removeEventListener("storage", cb); };
const readRaw = () => { try { return window.localStorage.getItem(CACHE) ?? ""; } catch { return ""; } };

function parseSnapshot(raw: string): Snapshot | null {
  try { const v = JSON.parse(raw); return v && typeof v.at === "string" && Array.isArray(v.mine) && Array.isArray(v.open) ? v : null; } catch { return null; }
}

export function MyPhone() {
  const { t: tr, locale } = useT();
  const { cfg, ready } = useRoutingConfig();
  const { tickets, ready: tReady } = useTickets();
  const actions = useRoutingActions();
  const admin = useIsAdmin();
  const today = useToday();
  const nowMs = useNowMs();
  const online = useOnline();
  const savedRaw = useSyncExternalStore(cacheSub, readRaw, () => "");
  const saved = useMemo(() => parseSnapshot(savedRaw), [savedRaw]);
  useEscalationTick();
  const live = useMemo(() => (ready && tReady ? myTeamWork(tickets, ME, cfg.teams, today) : null), [ready, tReady, tickets, cfg.teams, today]);
  useEffect(() => {
    if (live) { try { window.localStorage.setItem(CACHE, JSON.stringify({ at: new Date().toISOString(), ...live })); } catch { /* full or private: no saved copy */ } }
  }, [live]);

  const view = live ?? saved;
  if (!view) return <Loading label={tr("phone.loading")} />;
  const copy = !live && saved ? saved : null;
  return (
    <div className="mx-auto max-w-xl space-y-4" data-testid="my-phone">
      <header className="space-y-1">
        <h1 className="text-xl font-semibold text-ink">{tr("phone.title")}</h1>
        <p className="text-sm text-ink-muted">{tr("phone.sub")}</p>
        {(!online || copy) && <p role="status" className="rounded-md bg-surface-sunken px-3 py-2 text-sm text-ink-muted">{copy ? tr("phone.saved_copy", { when: formatDate(locale, copy.at) }) : ""}{online ? "" : tr("phone.offline")}</p>}
      </header>
      <section aria-label={tr("phone.mine")} className="space-y-2">
        <h2 className="flex items-center gap-2 text-base font-semibold">{tr("phone.mine")} <Badge>{view.mine.length}</Badge></h2>
        {!view.mine.length && <EmptyState title={tr("phone.nothing")} body={tr("phone.nothing_body")} />}
        <ul className="space-y-2">{view.mine.map((t) => <QueueItem key={t.id} t={t} cfg={cfg} actions={actions} admin={admin} today={today} nowMs={nowMs} big />)}</ul>
      </section>
      <section aria-label={tr("phone.waiting_region")} className="space-y-2">
        <h2 className="flex items-center gap-2 text-base font-semibold">{tr("phone.waiting")} <Badge>{view.open.length}</Badge></h2>
        <ul className="space-y-2">{view.open.map((t) => <QueueItem key={t.id} t={t} cfg={cfg} actions={actions} admin={admin} today={today} nowMs={nowMs} big />)}</ul>
      </section>
      <p className="flex flex-wrap gap-2 text-sm"><ButtonLink href="/tickets/teams" size="sm">{tr("phone.teams")}</ButtonLink><Link className="self-center text-accent-strong hover:underline" href="/tickets">{tr("work.all_tickets")}</Link></p>
    </div>
  );
}
