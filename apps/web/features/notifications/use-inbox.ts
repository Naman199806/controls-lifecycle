"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import { usePersona } from "@/features/personas/persona-provider";
import { useRole } from "@/features/roles";
import { INBOX_CHANGED_EVENT, loadInbox, markItemsDone, readDone, reopenItem, type InboxData } from "./inbox-api";
import { inQuietHours, openItems, roleView, visibleItems, type DoneMap, type InboxItem } from "./inbox-logic";
import { REVIEW_CHANGED_EVENT } from "../review/api";

const POLL_MS = 120_000;

/** Everything the bell and the inbox page share: the items, what is done, and the role's default view. */
export function useInbox() {
  const { persona, homeLineId } = usePersona();
  const { role } = useRole();
  const [data, setData] = useState<InboxData | null>(null);
  const [done, setDone] = useState<DoneMap>({});
  // The clock is read when data arrives (not during render), so prerender stays stable.
  const [now, setNow] = useState<Date | null>(null);

  useEffect(() => {
    let live = true;
    const reload = () => { loadInbox(persona, homeLineId).then((d) => { if (live) { setData(d); setNow(new Date()); } }, () => { /* best effort */ }); };
    const readLocal = () => { if (live) setDone(readDone()); };
    reload(); readLocal();
    const t = setInterval(reload, POLL_MS);
    window.addEventListener(REVIEW_CHANGED_EVENT, reload);
    window.addEventListener(INBOX_CHANGED_EVENT, readLocal);
    return () => {
      live = false; clearInterval(t);
      window.removeEventListener(REVIEW_CHANGED_EVENT, reload);
      window.removeEventListener(INBOX_CHANGED_EVENT, readLocal);
    };
  }, [persona, homeLineId]);

  const view = useMemo(() => roleView(role, homeLineId ?? (data ? data.items.find((i) => i.type === "change")?.lineId ?? null : null)), [role, homeLineId, data]);
  const open = useMemo(() => (data ? openItems(data.items, done) : null), [data, done]);
  const forMe = useMemo(() => (open ? visibleItems(open, view, {}) : null), [open, view]);
  const quiet = data && now ? inQuietHours(now, data.quiet) : false;

  const markDone = useCallback((items: InboxItem[]) => markItemsDone(items).then(setDone), []);
  const reopen = useCallback((id: string) => setDone(reopenItem(id)), []);

  return { data, now, done, open, forMe, view, role, quiet, markDone, reopen };
}
