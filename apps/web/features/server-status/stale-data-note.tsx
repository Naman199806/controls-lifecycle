"use client";
/** One line at the top of any page whose data may be older than the server's: the server is waking or down,
 *  and what is on screen came from the last successful sync (brief 151). Renders nothing otherwise. */
import { API_CONFIGURED } from "@/lib/api";
import { cx } from "@/components/ui/primitives";
import { staleNote } from "./labels";
import { useNow, useServerStatus } from "./use-server-status";

export function StaleDataNote({ className }: { className?: string }) {
  const s = useServerStatus();
  const now = useNow(30_000);
  const note = staleNote(s, API_CONFIGURED, now);
  if (!note) return null;
  return (
    <p role="note" data-stale-data className={cx("mb-4 rounded-md border border-line bg-surface-sunken px-3 py-2 text-xs text-ink-muted", className)}>
      {note}
    </p>
  );
}
