"use client";
/** The machine card at the machine: open faults, last 3 fixes, spares with stock, SOP buttons, start work / log
 *  work, and what was logged (including entries still waiting to send). Works from the saved copy offline. */
import { useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Skeleton } from "@/components/ui/primitives";
import { PartChip } from "@/components/parts/part-chip";
import { TemporaryRepairs } from "@/features/carry/temporary-list";
import { useLoad } from "@/features/plants/use-load";
import { useT } from "@/lib/i18n/use-locale";
import { formatDate, type Locale, type Translate } from "@/lib/i18n";
import { isMockMode, loadCard } from "./api";
import { cacheAgeLabel, durationLabel, minutesBetween } from "./logic";
import type { QueuedLog } from "./queue";
import type { FloorLogOut } from "./types";
import { offlineLineMain, sourceBadge } from "@/features/line-members/logic";
import { FloorLiveStrip } from "./live-strip";
import { BigButton, BigLink, PartBadge, SampleBadge, Section } from "./ui";
import { loadStarted, setStarted, useFloorSync } from "./use-floor-sync";

const enc = encodeURIComponent;
const whenIn = (locale: Locale) => (iso: string | null) => (iso ? formatDate(locale, iso, { day: "numeric", month: "short" }) : "");

function CardSkeleton({ t }: { t: Translate }) {
  return (
    <div aria-label={t("floor.loading_aria")} className="space-y-3">
      <Skeleton className="h-8 w-56" />
      {[0, 1, 2].map((i) => <Skeleton key={i} className="h-28 w-full" />)}
    </div>
  );
}

function LogLine({ log, waiting, t }: { log: Pick<FloorLogOut, "note" | "voice_text" | "photo_caption" | "minutes" | "logged_at"> & { parts_used: { catalog_number: string; quantity: number }[]; photo?: boolean }; waiting?: QueuedLog; t: Translate }) {
  const text = log.note ?? log.voice_text ?? log.photo_caption ?? (log.photo ? t("floor.entry_photo") : log.parts_used.length ? t("floor.entry_parts") : t("floor.entry_time"));
  return (
    <li className="flex flex-wrap items-baseline justify-between gap-2 py-2">
      <span className="min-w-0 flex-1 text-base text-ink">
        {log.voice_text && !log.note ? <span className="mr-1 text-sm font-semibold text-ink-muted">{t("floor.voice_prefix")}</span> : null}
        {text}
        {log.parts_used.length > 0 && (
          <span className="ml-2 text-sm text-ink-muted">· {log.parts_used.map((p) => `${p.quantity} × ${p.catalog_number}`).join(", ")}</span>
        )}
      </span>
      <span className="flex items-center gap-2 text-sm text-ink-muted">
        {log.minutes != null && <span className="tabular-nums">{durationLabel(log.minutes)}</span>}
        {waiting ? (
          <span className={waiting.status === "rejected" ? "rounded border-2 border-danger px-1.5 font-semibold text-danger" : "rounded border-2 border-accent bg-accent-soft px-1.5 font-semibold text-ink"}>
            {waiting.status === "rejected" ? t("floor.rejected") : t("floor.waiting")}
          </span>
        ) : <span>{cacheAgeLabel(log.logged_at, new Date(), t)}</span>}
      </span>
    </li>
  );
}

export function MachineCard({ machineId, onLog, onFault, onBack }: { machineId: string; onLog: () => void; onFault: (code: string) => void; onBack: () => void }) {
  const { t, locale } = useT();
  const when = whenIn(locale);
  const sync = useFloorSync();
  const load = useLoad(() => loadCard(machineId), [machineId, sync.lastSent]);
  const [started, setStartedAt] = useState<string | null>(null);
  const [now, setNow] = useState(() => new Date());
  const [typed, setTyped] = useState("");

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
        <BigButton onClick={onBack}>{t("floor.back_to_scan")}</BigButton>
      </div>
    );
  }
  if (!load.data) return <CardSkeleton t={t} />;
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
            {fromCache ? <span className="rounded border-2 border-accent bg-accent-soft px-1.5 font-semibold text-ink">{t("floor.saved_copy", { age: cacheAgeLabel(card.fetched_at, now, t) })}</span> : <span>{t("floor.up_to_date")}</span>}
            {isMockMode() && <SampleBadge />}
          </p>
        </div>
      </header>
      {!fromCache && <FloorLiveStrip lineId={m.line_id} lineName={m.line_name} />}

      <section aria-label={t("card.whats_wrong")} className="rounded-lg border-2 border-danger bg-surface" data-testid="whats-wrong">
        <h2 className="border-b-2 border-danger bg-danger-soft px-4 py-2.5 text-base font-semibold text-danger">{t("card.whats_wrong")}</h2>
        <div className="space-y-3 px-4 py-3">
          {card.open_faults.length > 0 && (
            <div className="grid gap-2">
              <p className="text-sm text-ink-muted">{t("card.open_stops")}</p>
              {[...card.open_faults].sort((a, b) => b.started_at.localeCompare(a.started_at)).map((f) => (
                <BigButton key={f.id} onClick={() => onFault(f.fault_code || "UNKNOWN")} className="min-h-14 w-full justify-start text-left" aria-label={`${f.fault_code ?? t("card.fault")}: ${f.title}`}>
                  {f.fault_code ? <span className="font-mono">{f.fault_code}</span> : null}<span className="min-w-0">{f.title}</span>
                </BigButton>
              ))}
            </div>
          )}
          <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (typed.trim()) onFault(typed.trim()); }}>
            <input aria-label={t("card.type_code")} value={typed} onChange={(e) => setTyped(e.target.value)} placeholder={t("card.code_ph")} maxLength={40}
              className="min-h-12 min-w-0 flex-1 rounded-lg border-2 border-ink/60 bg-surface px-3 text-base text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none" />
            <BigButton type="submit" disabled={!typed.trim()}>{t("card.find")}</BigButton>
          </form>
        </div>
      </section>

      <TemporaryRepairs machineId={machineId} />

      <div className="grid gap-3 sm:grid-cols-2">
        {started ? (
          <BigButton tone="primary" onClick={onLog} className="min-h-16 text-lg">
            {t("floor.log_work_on_job", { dur: durationLabel(minutesBetween(started, now)) })}
          </BigButton>
        ) : (
          <BigButton tone="primary" onClick={start} className="min-h-16 text-lg">{t("floor.start_work")}</BigButton>
        )}
        <BigButton onClick={onLog} className="min-h-16 text-lg">{started ? t("floor.add_note_photo") : t("floor.log_work")}</BigButton>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <Section title={t("floor.faults")} count={card.open_faults.length} tone={card.open_faults.length ? "danger" : undefined}>
          {card.open_faults.length === 0 ? <p className="text-base text-ink-muted">{t("floor.faults_none")}</p> : (
            <ul className="divide-y divide-line">
              {card.open_faults.map((f) => (
                <li key={f.id} className="py-2">
                  <p className="text-base font-semibold text-ink">{f.title}</p>
                  <p className="text-sm text-ink-muted">{f.fault_code ? <><span className="font-mono">{f.fault_code}</span> · </> : null}{f.status === "open" ? t("card.fault_status_open") : f.status} · {t("floor.since", { date: when(f.started_at) })}</p>
                </li>
              ))}
            </ul>
          )}
        </Section>

        <Section title={t("floor.fixes")} count={card.fixes.length}>
          {card.fixes.length === 0 ? <p className="text-base text-ink-muted">{t("floor.fixes_none")}</p> : (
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

        <Section title={t("floor.spares")} count={card.spares.length}>
          {card.spares.length === 0 ? <p className="text-base text-ink-muted">{t("floor.spares_none")}</p> : (
            <ul className="divide-y divide-line">
              {card.spares.map((p) => (
                <li key={`${p.catalog_number}-${p.series ?? ""}`} className="flex flex-wrap items-center justify-between gap-2 py-2">
                  <span><PartChip catalog={p.raw_catalog_number} noReserve /> <span className="text-sm text-ink-muted">· {t("floor.fitted", { n: p.installed })}</span></span>
                  <PartBadge spare={p} />
                </li>
              ))}
            </ul>
          )}
        </Section>

        <Section title={t("card.line_main")} count={lineMain.length}>
          {lineMain.length === 0 ? <p className="text-base text-ink-muted">{t("card.line_main_none")}</p> : (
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

        <Section title={t("floor.sops")} count={card.sops.length}>
          {card.sops.length === 0 ? <p className="text-base text-ink-muted">{t("floor.sops_none")}</p> : (
            <div className="grid gap-2">
              {card.sops.map((x) => (
                <BigLink key={x.id} href={`/lines/${enc(m.line_id)}/sops/${enc(x.id)}`} className="justify-start text-left">
                  <span className="rounded bg-surface-sunken px-1.5 text-xs">{x.kind}</span>{x.title}
                </BigLink>
              ))}
            </div>
          )}
          <BigLink href={`/voice/${enc(m.line_id)}`} className="mt-2 w-full">{t("floor.ask_voice")}</BigLink>
        </Section>
      </div>

      <Section title={t("floor.logged_here")} count={card.recent_logs.length + pendingHere.length}>
        {card.recent_logs.length + pendingHere.length === 0 ? <p className="text-base text-ink-muted">{t("floor.logged_none")}</p> : (
          <ul className="divide-y divide-line" aria-label={t("floor.logged_here")}>
            {pendingHere.map((x) => <LogLine key={x.log.client_id} t={t} waiting={x} log={{ ...x.log, note: x.log.note ?? null, voice_text: x.log.voice_text ?? null, photo_caption: x.log.photo_caption ?? null, minutes: x.log.minutes ?? null, photo: !!x.photoId }} />)}
            {card.recent_logs.map((x) => <LogLine key={x.id} t={t} log={{ ...x, photo: !!x.photo_url }} />)}
          </ul>
        )}
      </Section>
    </div>
  );
}
