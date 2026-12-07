"use client";
import { useEffect, useState } from "react";
import { unreadCount } from "./api";
import { badgeText } from "./logic";

const POLL_MS = 120_000;

/** Unread alert count for the nav (Promote to components/shell: the Alerts nav item shows it). */
export function useUnreadAlerts(): number | null {
  const [n, setN] = useState<number | null>(null);
  useEffect(() => {
    let live = true;
    const load = () => unreadCount().then((x) => { if (live) setN(x); }, () => { /* badge is best effort */ });
    load();
    const t = setInterval(load, POLL_MS);
    return () => { live = false; clearInterval(t); };
  }, []);
  return n;
}

export function UnreadAlertsBadge() {
  const text = badgeText(useUnreadAlerts() ?? 0);
  if (!text) return null;
  return (
    <span className="ml-auto inline-flex min-w-5 items-center justify-center rounded-full bg-accent px-1.5 text-xs font-semibold tabular-nums text-ink"
      aria-label={`${text} unread alerts`}>{text}</span>
  );
}
