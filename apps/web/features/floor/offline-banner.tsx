"use client";
/** Offline honesty (brief 251): says plainly when there is no signal, counts everything waiting to send across the floor
 *  queues, and never claims a thing is saved on the server before it is. Tap the count for what is waiting. */
import { useEffect, useState } from "react";
import { cx } from "@/components/ui/primitives";
import { useChangeoverOutbox } from "../changeovers/outbox";
import { useWaitingRounds } from "../rounds/outbox";
import { useReasonOutbox } from "../stop-reasons/reason-outbox";
import { BottomSheet, StatusMark } from "./glove-ui";
import { offlineText, totalWaiting, waitingLines, type Waiting } from "./glove";
import { OUTBOX_KEY, parseOutbox } from "./outbox";

function useOnline(): boolean {
  const [on, setOn] = useState(true);
  useEffect(() => {
    // Connection state is only known after mount.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setOn(navigator.onLine);
    const up = () => setOn(true), down = () => setOn(false);
    window.addEventListener("online", up); window.addEventListener("offline", down);
    return () => { window.removeEventListener("online", up); window.removeEventListener("offline", down); };
  }, []);
  return on;
}

function useTicketsWaiting(): number {
  const [n, setN] = useState(0);
  useEffect(() => {
    const read = () => { try { setN(parseOutbox(window.localStorage.getItem(OUTBOX_KEY)).length); } catch { setN(0); } };
    read();
    const t = window.setInterval(read, 2000);
    window.addEventListener("storage", read);
    return () => { window.clearInterval(t); window.removeEventListener("storage", read); };
  }, []);
  return n;
}

/** `logs`: work logs waiting in the floor app's own queue (known only inside the floor app). `quietWhenOnline`: the home shows its own badges while online. */
export function OfflineBanner({ logs = 0, quietWhenOnline = false }: { logs?: number; quietWhenOnline?: boolean }) {
  const online = useOnline();
  const tickets = useTicketsWaiting();
  const rounds = useWaitingRounds();
  const reasons = useReasonOutbox().waiting.length;
  const changeovers = useChangeoverOutbox().waiting.length;
  const [open, setOpen] = useState(false);
  const w: Waiting = { tickets, logs, reasons, rounds, changeovers };
  const n = totalWaiting(w);
  if ((online && n === 0) || (online && quietWhenOnline)) return null;
  const lines = waitingLines(w);
  return (
    <>
      <div role="status" aria-live="polite" data-testid="offline-banner" data-online={online ? "yes" : "no"}
        className={cx("flex min-h-14 flex-wrap items-center justify-between gap-2 rounded-lg border-2 px-3 py-2 text-base font-semibold text-ink",
          online ? "border-accent bg-accent-soft" : "border-danger bg-danger-soft")}>
        <span className="flex flex-wrap items-center gap-x-3">
          {!online && <StatusMark status="offline" label="Offline" />}
          <span data-testid="waiting-count">{offlineText(n, online)}</span>
        </span>
        {n > 0 && <button type="button" onClick={() => setOpen(true)} className="min-h-14 rounded-md border-2 border-ink/70 bg-surface px-3 text-sm">What is waiting</button>}
      </div>
      <BottomSheet open={open} title={`${n} waiting to send`} onClose={() => setOpen(false)}>
        <ul className="list-disc space-y-1 pl-5 text-base">{lines.map((l) => <li key={l}>{l}</li>)}</ul>
        <p className="text-base text-ink-muted">These are saved on this phone only. They are sent when you have signal; nothing is on the server until then.</p>
      </BottomSheet>
    </>
  );
}
