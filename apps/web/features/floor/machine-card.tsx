"use client";
/** The machine card at the machine: open faults, last 3 fixes, spares with stock, SOP buttons, start work / log
 *  work, and what was logged (including entries still waiting to send). Works from the saved copy offline. */
import { useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Skeleton } from "@/components/ui/primitives";
import { PartChip } from "@/components/parts/part-chip";
import { useLoad } from "@/features/plants/use-load";
import { isMockMode, loadCard } from "./api";
import { cacheAgeLabel, durationLabel, minutesBetween } from "./logic";
import type { QueuedLog } from "./queue";
import type { FloorLogOut } from "./types";
import { offlineLineMain, sourceBadge } from "@/features/line-members/logic";
import { BigButton, BigLink, PartBadge, SampleBadge, Section } from "./ui";
import { loadStarted, setStarted, useFloorSync } from "./use-floor-sync";

const enc = encodeURIComponent;
const when = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "");

function CardSkeleton() {
  return (
    <div aria-label="Loading machine" className="space-y-3">
      <Skeleton className="h-8 w-56" />
      {[0, 1, 2].map((i) => <Skeleton key={i} className="h-28 w-full" />)}
    </div>
  );
}

function LogLine({ log, waiting }: { log: Pick<FloorLogOut, "note" | "voice_text" | "photo_caption" | "minutes" | "logged_at"> & { parts_used: { catalog_number: string; quantity: number }[]; photo?: boolean }; waiting?: QueuedLog }) {
  const text = log.note ?? log.voice_text ?? log.photo_caption ?? (log.photo ? "Photo" : log.parts_used.length ? "Parts used" : "Time on job");
  return (
    <li className="flex flex-wrap items-baseline justify-between gap-2 py-2">
      <span className="min-w-0 flex-1 text-base text-ink">
        {log.voice_text && !log.note ? <span className="mr-1 text-sm font-semibold text-ink-muted">Voice:</span> : null}
        {text}
        {log.parts_used.length > 0 && (
          <span className="ml-2 text-sm text-ink-muted">· {log.parts_used.map((p) => `${p.quantity} × ${p.catalog_number}`).join(", ")}</span>
        )}
      </span>
      <span className="flex items-center gap-2 text-sm text-ink-muted">
        {log.minutes != null && <span className="tabular-nums">{durationLabel(log.minutes)}</span>}
        {waiting ? (
          <span className={waiting.status === "rejected" ? "rounded border-2 border-danger px-1.5 font-semibold text-danger" : "rounded border-2 border-accent bg-accent-soft px-1.5 font-semibold text-ink"}>
            {waiting.status === "rejected" ? "Not accepted" : "Waiting to send"}
          </span>
        ) : <span>{cacheAgeLabel(log.logged_at)}</span>}
      </span>
    </li>
  );
}

export function MachineCard({ machineId, onLog, onBack }: { machineId: string; onLog: () => void; onBack: () => void }) {
  const sync = useFloorSync();
  const load = useLoad(() => loadCard(machineId), [machineId, sync.lastSent]);
  const [started, setStartedAt] = useState<string | null>(null);
  const [now, setNow] = useState(() => new Date());

  useEffect(() => {
    // localStorage is only readable after mount.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setStartedAt(loadStarted()[machineId] ?? null);
    const t = window.setInterval(() => setNow(new Date()), 30_000);
    return () => window.clearInterval(t);
  }, [machineId]);

  if (load.error) {
    return (
      <div className="space-y-3">
        <ErrorNotice error={load.error} />
        <BigButton onClick={onBack}>Back to scan</BigButton>
      </div>
    );
  }
  if (!load.data) return <CardSkeleton />;
  const { card, fromCache } = load.data;
  const m = card.machine;
  const lineMain = offlineLineMain(card);          // line main first, then your own drafts; none on an old saved card
  const waiting = sync.queue.filter((x) => x.log.machine_id === machineId);
  const sent = new Set(card.recent_logs.map((x) => x.client_id));
  const pendingHere = waiting.filter((x) => !sent.has(x.log.client_id));

  const start = () => { const iso = new Date().toISOString(); setStarted(machineId, iso); setStartedAt(iso); };

  return (
    <div className="space-y-4" data-testid="machine-card">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-sm font-medium text-ink-muted">{m.plant_name} · {m.line_name}</p>
          <h1 className="text-2xl font-bold text-ink">{m.name}</h1>
          <p className="mt-1 flex flex-wrap items-center gap-2 text-sm text-ink-muted">
            {fromCache ? <span className="rounded border-2 border-accent bg-accent-soft px-1.5 font-semibold text-ink">Saved copy from {cacheAgeLabel(card.fetched_at, now)} (offline)</span> : <span>Up to date</span>}
            {isMockMode() && <SampleBadge />}
          </p>
        </div>
      </header>

      <div className="grid gap-3 sm:grid-cols-2">
        {started ? (
          <BigButton tone="primary" onClick={onLog} className="min-h-16 text-lg">
            Log work · {durationLabel(minutesBetween(started, now))} on job
          </BigButton>
        ) : (
          <BigButton tone="primary" onClick={start} className="min-h-16 text-lg">Start work</BigButton>
        )}
        <BigButton onClick={onLog} className="min-h-16 text-lg">{started ? "Add a note or photo" : "Log work"}</BigButton>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <Section title="Open faults" count={card.open_faults.length} tone={card.open_faults.length ? "danger" : undefined}>
          {card.open_faults.length === 0 ? <p className="text-base text-ink-muted">No open faults on this machine.</p> : (
            <ul className="divide-y divide-line">
              {card.open_faults.map((f) => (
                <li key={f.id} className="py-2">
                  <p className="text-base font-semibold text-ink">{f.title}</p>
                  <p className="text-sm text-ink-muted">{f.fault_code ? <><span className="font-mono">{f.fault_code}</span> · </> : null}{f.status} · since {when(f.started_at)}</p>
                </li>
              ))}
            </ul>
          )}
        </Section>

        <Section title="Last fixes" count={card.fixes.length}>
          {card.fixes.length === 0 ? <p className="text-base text-ink-muted">No fixes recorded yet.</p> : (
            <ol className="divide-y divide-line">
              {card.fixes.map((f) => (
                <li key={`${f.source}-${f.id}`} className="py-2">
                  <p className="text-base text-ink">{f.fix}</p>
                  <p className="text-sm text-ink-muted">{f.title}{f.fault_code ? ` · ${f.fault_code}` : ""} · {when(f.done_at)}</p>
                </li>
              ))}
            </ol>
          )}
        </Section>

        <Section title="Spares" count={card.spares.length}>
          {card.spares.length === 0 ? <p className="text-base text-ink-muted">No parts known for this machine yet.</p> : (
            <ul className="divide-y divide-line">
              {card.spares.map((p) => (
                <li key={`${p.catalog_number}-${p.series ?? ""}`} className="flex flex-wrap items-center justify-between gap-2 py-2">
                  <span><PartChip catalog={p.raw_catalog_number} noReserve /> <span className="text-sm text-ink-muted">· {p.installed} fitted</span></span>
                  <PartBadge spare={p} />
                </li>
              ))}
            </ul>
          )}
        </Section>

        <Section title="Line main for this machine" count={lineMain.length}>
          {lineMain.length === 0 ? <p className="text-base text-ink-muted">Nothing on line main for this machine yet.</p> : (
            <ul className="divide-y divide-line">
              {lineMain.map((x) => (
                <li key={`${x.label}-${x.library_item_id ?? x.workspace_item_id}`} className="py-2">
                  <p className="text-base font-semibold text-ink">{x.title}</p>
                  <p className="text-sm font-medium text-ink-muted">{sourceBadge(x).text}</p>
                  {x.text && <p className="mt-1 whitespace-pre-wrap text-base text-ink">{x.text}</p>}
                </li>
              ))}
            </ul>
          )}
        </Section>

        <Section title="SOPs" count={card.sops.length}>
          {card.sops.length === 0 ? <p className="text-base text-ink-muted">No approved SOPs for this machine yet.</p> : (
            <div className="grid gap-2">
              {card.sops.map((x) => (
                <BigLink key={x.id} href={`/lines/${enc(m.line_id)}/sops/${enc(x.id)}`} className="justify-start text-left">
                  <span className="rounded bg-surface-sunken px-1.5 text-xs uppercase">{x.kind}</span>{x.title}
                </BigLink>
              ))}
            </div>
          )}
          <BigLink href={`/voice/${enc(m.line_id)}`} className="mt-2 w-full">Ask by voice</BigLink>
        </Section>
      </div>

      <Section title="Logged here" count={card.recent_logs.length + pendingHere.length}>
        {card.recent_logs.length + pendingHere.length === 0 ? <p className="text-base text-ink-muted">Nothing logged yet. Tap Log work when you are done.</p> : (
          <ul className="divide-y divide-line" aria-label="Logged here">
            {pendingHere.map((x) => <LogLine key={x.log.client_id} waiting={x} log={{ ...x.log, note: x.log.note ?? null, voice_text: x.log.voice_text ?? null, photo_caption: x.log.photo_caption ?? null, minutes: x.log.minutes ?? null, photo: !!x.photoId }} />)}
            {card.recent_logs.map((x) => <LogLine key={x.id} log={{ ...x, photo: !!x.photo_url }} />)}
          </ul>
        )}
      </Section>
    </div>
  );
}
