"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import { usePersona } from "@/features/personas/persona-provider";
import { useRole } from "@/features/roles";
import { INBOX_CHANGED_EVENT, loadInbox, markItemsDone, readDone, readSnoozed, reopenItem, snoozeItemsUntil, type InboxData } from "./inbox-api";
import { bellItems, deliveryOf, openItems, quietReason, roleView, visibleItems, type DoneMap, type InboxItem, type SnoozeMap } from "./inbox-logic";
import { REVIEW_CHANGED_EVENT } from "../review/api";

const POLL_MS = 120_000;
/** Snoozes end by themselves: look again every minute. */
const TICK_MS = 60_000;

/** Everything the bell and the inbox page share: the items, what is done or snoozed, and the role's default view. */
export function useInbox() {
  const { persona, homeLineId } = usePersona();
  const { role } = useRole();
  const [data, setData] = useState<InboxData | null>(null);
  const [done, setDone] = useState<DoneMap>({});
  const [snoozed, setSnoozed] = useState<SnoozeMap>({});
  // The clock is read when data arrives (not during render), so prerender stays stable.
  const [now, setNow] = useState<Date | null>(null);

  useEffect(() => {
    // Brief 384: who is looking decides what is in it; asking before that is known asks everything twice.
    if (persona === null) return;
    let live = true;
    const reload = () => { loadInbox(persona, homeLineId).then((d) => { if (live) { setData(d); setNow(new Date()); } }, () => { /* best effort */ }); };
    const readLocal = () => { if (live) { setDone(readDone()); setSnoozed(readSnoozed()); setNow(new Date()); } };
    reload(); readLocal();
    const t = setInterval(reload, POLL_MS);
    const tick = setInterval(readLocal, TICK_MS);
    window.addEventListener(REVIEW_CHANGED_EVENT, reload);
    window.addEventListener(INBOX_CHANGED_EVENT, readLocal);
    return () => {
      live = false; clearInterval(t); clearInterval(tick);
      window.removeEventListener(REVIEW_CHANGED_EVENT, reload);
      window.removeEventListener(INBOX_CHANGED_EVENT, readLocal);
    };
  }, [persona, homeLineId]);

  const view = useMemo(() => roleView(role, homeLineId ?? (data ? data.items.find((i) => i.type === "change")?.lineId ?? null : null)), [role, homeLineId, data]);
  const open = useMemo(() => (data && now ? openItems(data.items, done, snoozed, now) : null), [data, done, snoozed, now]);
  const forMe = useMemo(() => (open ? visibleItems(open, view, {}) : null), [open, view]);
  const ctx = useMemo(() => (data && now ? { now, quiet: data.quiet, calendar: data.calendar } : null), [data, now]);
  /** Why things are held right now: "quiet-hours", "off-shift" or null. */
  const quiet = ctx ? quietReason(ctx) : null;
  /** What needs me and is not held: the bell's number. FYI never counts. */
  const counted = useMemo(() => (forMe && ctx ? bellItems(forMe, ctx, { digest: data?.digestMode }) : null), [forMe, ctx, data]);
  const deliver = useCallback((i: InboxItem) => (ctx ? deliveryOf(i, ctx) : { held: false, breaksThrough: false, why: null }), [ctx]);

  const markDone = useCallback((items: InboxItem[]) => markItemsDone(items).then((m) => { setDone(m); setSnoozed(readSnoozed()); }), []);
  const snooze = useCallback((items: InboxItem[], until: Date) => snoozeItemsUntil(items, until).then(setSnoozed), []);
  const reopen = useCallback((id: string) => reopenItem(id).then((m) => { setDone(m.done); setSnoozed(m.snoozed); }), []);

  return { data, now, done, snoozed, open, forMe, counted, view, role, quiet, deliver, markDone, snooze, reopen };
}
