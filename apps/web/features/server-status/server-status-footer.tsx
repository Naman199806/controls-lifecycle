"use client";
/** Footer line with the server's state (up, waking, down) and, while it wakes, a plain-words banner with
 *  a progress hint (brief 151). Mount once in the app shell, after <main>. */
import { API_CONFIGURED, EXPECTED_WAKE_MS, WAKING_MESSAGE, wakeProgress } from "@/lib/api";
import { cx } from "@/components/ui/primitives";
import { statusView, wakeHint, type StatusTone } from "./labels";
import { useNow, useServerStatus } from "./use-server-status";

const DOT: Record<StatusTone, string> = {
  success: "bg-success",
  accent: "bg-accent animate-pulse",
  danger: "bg-danger",
  muted: "bg-ink-faint",
};

export function ServerStatusFooter({ className }: { className?: string }) {
  const s = useServerStatus();
  const now = useNow(s.state === "waking" ? 1_000 : 30_000);
  const view = statusView(s, API_CONFIGURED, now);
  return (
    <>
      {s.state === "waking" && <WakingBanner wakingSince={s.wakingSince} now={now} />}
      <footer data-server-status={s.state} className={cx("border-t border-line px-4 py-2 text-xs text-ink-muted md:px-8", className)}>
        <p role="status" aria-live="polite" className="mx-auto flex max-w-[1400px] items-center gap-2">
          <span aria-hidden className={cx("inline-block h-2 w-2 shrink-0 rounded-full", DOT[view.tone])} />
          <span className="font-medium text-ink">{view.label}</span>
          {view.detail && <span className="tabular-nums">· {view.detail}</span>}
        </p>
      </footer>
    </>
  );
}

export function WakingBanner({ wakingSince, now }: { wakingSince: number | null; now: number }) {
  const pct = Math.round(wakeProgress(wakingSince, now) * 100);
  return (
    <div data-server-waking className="fixed inset-x-3 top-16 z-40 mx-auto max-w-md rounded-lg border border-accent/40 bg-surface px-4 py-3 shadow-pop md:inset-x-auto md:bottom-12 md:right-6 md:top-auto md:w-[28rem] md:max-w-none">
      <p className="text-sm font-semibold text-ink">{WAKING_MESSAGE}</p>
      <p className="mt-0.5 text-xs text-ink-muted">
        The free server sleeps after 15 quiet minutes. This page loads on its own when it is ready.
      </p>
      <div role="progressbar" aria-label="Waking the server" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}
        className="mt-2 h-1.5 overflow-hidden rounded-full bg-surface-sunken">
        <div className="h-full rounded-full bg-accent transition-[width] duration-1000" style={{ width: `${pct}%` }} />
      </div>
      <p className="mt-1 text-xs tabular-nums text-ink-muted">{wakeHint(wakingSince, now, EXPECTED_WAKE_MS)}</p>
    </div>
  );
}
