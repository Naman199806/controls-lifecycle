"use client";
/** What the floor pages show about being offline (brief 294): the "Offline, showing 10:42" line, and the list of what
 *  waits to be sent with conflicts in plain words. Never says "saved" for something only on the phone. */
import { Button } from "@/components/ui/primitives";
import { useOnline } from "./offline-bar";
import { dismissOffline, sendNow, useOfflineQueue } from "./device-queue";
import { needsPerson, queueSummary, waiting } from "./queue";
import { offlineLine } from "./snapshot";

/** Under a page header. `savedAt`: when the data on screen was fresh (from useSnapshot); null if it is live. */
export function OfflineLine({ savedAt }: { savedAt: string | null }) {
  const online = useOnline();
  const text = offlineLine({ online, savedAt });
  if (!text) return null;
  return <p role="status" data-testid="offline-line" className="rounded-md border border-line bg-surface px-3 py-2 text-sm font-medium text-ink">{text}</p>;
}

/** The waiting list. Renders nothing when the queue is empty. Conflicts stay until the person taps "Got it". */
export function WaitingPanel({ kinds }: { kinds?: string[] }) {
  const { items, storageError } = useOfflineQueue();
  const online = useOnline();
  const mine = kinds ? items.filter((x) => kinds.includes(x.kind)) : items;
  if (!mine.length && !storageError) return null;
  const summary = queueSummary(mine);
  return (
    <section aria-label="Waiting to send" data-testid="waiting-panel" className="rounded-lg border-2 border-line-strong bg-surface p-3 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-semibold text-ink" data-testid="queue-summary">{summary}</p>
        {waiting(mine).length > 0 && online && <Button onClick={() => void sendNow()}>Send now</Button>}
      </div>
      {storageError && <p role="alert" className="mt-2 text-danger">This phone could not keep that. It is not saved. Try again or write it down.</p>}
      <p className="mt-1 text-ink-muted">{online ? "Sending in the order you did them." : "No signal. These are on this phone only; nothing is on the server until it sends."}</p>
      <ul className="mt-2 space-y-2">
        {mine.map((x) => (
          <li key={x.id} data-testid="queued-item" data-status={x.status} className="rounded-md border border-line px-3 py-2">
            <p className="font-medium text-ink">{x.label}</p>
            <p className="text-xs text-ink-muted">{x.status === "waiting" ? "Waiting to send" : x.status === "conflict" ? "Not applied" : "Refused"}</p>
            {x.message && <p className="mt-1 text-ink" data-testid="queue-conflict">{x.message}</p>}
            {needsPerson([x]).length > 0 && <Button className="mt-2" onClick={() => void dismissOffline(x.id)}>Got it</Button>}
          </li>
        ))}
      </ul>
    </section>
  );
}
