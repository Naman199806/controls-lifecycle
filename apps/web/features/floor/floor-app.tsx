"use client";
/**
 * The floor app: one full-screen page, so it works offline once loaded. The view lives in the query string and
 * moves with history.pushState (no server round trip): /floor (scan + recent machines), ?t=<token> (a scanned
 * label), ?m=<machine> (the card), ?m=<machine>&log=1 (log work).
 */
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Skeleton } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { resolveToken } from "./api";
import { cachedCard, recentCards } from "./idb";
import { cacheAgeLabel } from "./logic";
import { LogWork } from "./log-work";
import { MachineCard } from "./machine-card";
import { Scanner } from "./scan";
import { BigButton, Section, SyncBar } from "./ui";
import { FloorSyncProvider, useFloorSync } from "./use-floor-sync";

function go(params: Record<string, string | null | undefined>, replace = false) {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v) qs.set(k, v);
  const url = qs.size ? `/floor?${qs}` : "/floor";
  if (replace) window.history.replaceState(null, "", url);
  else window.history.pushState(null, "", url);
}

function Resolving({ token }: { token: string }) {
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    let live = true;
    resolveToken(token).then(
      (r) => { if (live) go({ m: r.machine_id, tag: r.tag_id }, true); },
      (e) => { if (live) setError(e); },
    );
    return () => { live = false; };
  }, [token]);
  if (!error) return <div aria-label="Opening machine" className="space-y-3"><Skeleton className="h-8 w-56" /><Skeleton className="h-28 w-full" /></div>;
  return (
    <div className="space-y-4">
      <ErrorNotice error={error} />
      <Scanner onToken={(t) => go({ t })} />
    </div>
  );
}

function Home() {
  const sync = useFloorSync();
  const recent = useLoad(() => recentCards(), [sync.lastSent]);
  const rejected = sync.queue.filter((x) => x.status === "rejected");
  return (
    <div className="space-y-4">
      <Scanner onToken={(t) => go({ t })} />

      {sync.conflicts.length > 0 && (
        <div role="status" className="rounded-lg border-2 border-info bg-info-soft px-3 py-2 text-base text-ink">
          {sync.conflicts.length === 1 ? "One entry was changed after it was sent" : `${sync.conflicts.length} entries were changed after they were sent`}
          : both versions are kept, nothing was overwritten.
          <button type="button" onClick={sync.dismissConflicts} className="ml-2 min-h-10 font-semibold underline">OK</button>
        </div>
      )}

      {rejected.length > 0 && (
        <Section title="Not accepted" count={rejected.length} tone="danger">
          <ul className="divide-y divide-line">
            {rejected.map((x) => (
              <li key={x.log.client_id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <span className="text-base text-ink">{x.log.note ?? x.log.voice_text ?? "Log entry"} <span className="text-sm text-danger">· {x.error}</span></span>
                <BigButton tone="danger" onClick={() => sync.remove(x.log.client_id)}>Discard</BigButton>
              </li>
            ))}
          </ul>
        </Section>
      )}

      <Section title="Recent machines" count={recent.data?.length}>
        {recent.data == null ? <Skeleton className="h-12 w-full" /> : recent.data.length === 0 ? (
          <p className="text-base text-ink-muted">Machines you open are saved here (the last 50), so they work without signal.</p>
        ) : (
          <ul className="grid gap-2 sm:grid-cols-2" aria-label="Recent machines">
            {recent.data.map(({ card }) => (
              <li key={card.machine.id}>
                <button type="button" onClick={() => go({ m: card.machine.id })}
                  className="flex min-h-14 w-full flex-col items-start justify-center rounded-lg border-2 border-ink/50 bg-surface px-3 py-2 text-left hover:bg-surface-sunken focus-visible:outline-3 focus-visible:outline-accent">
                  <span className="text-base font-semibold text-ink">{card.machine.name}</span>
                  <span className="text-sm text-ink-muted">
                    {card.machine.line_name} · {card.open_faults.length ? `${card.open_faults.length} open fault${card.open_faults.length > 1 ? "s" : ""}` : "no open faults"} · saved {cacheAgeLabel(card.fetched_at)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </Section>
      <p className="text-sm text-ink-muted">
        Need labels? <Link href="/floor/labels" className="font-semibold text-ink underline">Print QR labels for a line</Link>
      </p>
    </div>
  );
}

function LogView({ machineId, tagId }: { machineId: string; tagId: string | null }) {
  const c = useLoad(async () => ({ hit: await cachedCard(machineId) }), [machineId]);
  if (!c.data && c.error == null) return <Skeleton className="h-28 w-full" />;
  return <LogWork machineId={machineId} machineName={c.data?.hit?.card.machine.name ?? "This machine"} tagId={tagId}
    onDone={() => go({ m: machineId, tag: tagId })} />;
}

function FloorInner() {
  const q = useSearchParams();
  const token = q.get("t");
  const machine = q.get("m");
  const tag = q.get("tag");
  const log = q.get("log") === "1";
  const back = useCallback(() => go({}), []);

  return (
    <main data-bare-page className="min-h-screen bg-canvas text-ink">
      <div className="mx-auto max-w-5xl space-y-4 px-4 py-3">
        <nav className="flex items-center justify-between gap-3">
          {machine || token ? (
            <BigButton onClick={() => (log ? go({ m: machine, tag }) : back())} aria-label={log ? "Back to machine" : "Back to scan"}>
              ← {log ? "Machine" : "Scan"}
            </BigButton>
          ) : <span className="text-lg font-bold">Floor</span>}
          <Link href="/" className="min-h-12 content-center px-2 text-sm font-semibold text-ink-muted underline">Leave floor app</Link>
        </nav>
        <SyncBar />
        {token ? <Resolving key={token} token={token} />
          : machine && log ? <LogView key={`log-${machine}`} machineId={machine} tagId={tag} />
          : machine ? <MachineCard key={machine} machineId={machine} onLog={() => go({ m: machine, tag, log: "1" })} onBack={back} />
          : <Home />}
      </div>
    </main>
  );
}

export function FloorApp() {
  return (
    <FloorSyncProvider>
      <FloorInner />
    </FloorSyncProvider>
  );
}
