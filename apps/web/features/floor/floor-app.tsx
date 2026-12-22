"use client";
/**
 * The floor app: one full-screen page, so it works offline once loaded. The view lives in the query string and
 * moves with history.pushState (no server round trip): /floor (scan + recent machines), ?t=<token> (a scanned
 * label), ?m=<machine> (the card), ?m=<machine>&log=1 (log work).
 */
import { BarePage } from "@/components/shell/bare-page";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Skeleton } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { useLocale, useT } from "@/lib/i18n/use-locale";
import { resolveToken } from "./api";
import { cachedCard, recentCards } from "./idb";
import { cacheAgeLabel } from "./logic";
import { normCode, rankCauses } from "./fault-logic";
import { FaultView } from "./fault-view";
import { FloorHome } from "./floor-home";
import { LineBookList, MachineTickets, ShiftBoard } from "./floor-lists";
import { FloorOutboxProvider } from "./floor-outbox";
import { FloorNewTicket } from "./floor-ticket";
import { MyPhone } from "../teams/my-phone";
import { LogWork } from "./log-work";
import { MachineCard } from "./machine-card";
import { Scanner } from "./scan";
import { BigButton, Section, SyncBar } from "./ui";
import { HoldButton } from "./glove-ui";
import { OfflineBanner } from "./offline-banner";
import { FloorSyncProvider, useFloorSync } from "./use-floor-sync";

function go(params: Record<string, string | null | undefined>, replace = false) {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v) qs.set(k, v);
  const url = qs.size ? `/floor?${qs}` : "/floor";
  if (replace) window.history.replaceState(null, "", url);
  else window.history.pushState(null, "", url);
}

function Resolving({ token }: { token: string }) {
  const { t } = useT();
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    let live = true;
    resolveToken(token).then(
      (r) => { if (live) go({ m: r.machine_id, tag: r.tag_id }, true); },
      (e) => { if (live) setError(e); },
    );
    return () => { live = false; };
  }, [token]);
  if (!error) return <div aria-label={t("floor.opening_aria")} className="space-y-3"><Skeleton className="h-8 w-56" /><Skeleton className="h-28 w-full" /></div>;
  return (
    <div className="space-y-4">
      <ErrorNotice error={error} />
      <Scanner onToken={(t) => go({ t })} />
    </div>
  );
}

function ScanHome() {
  const { t } = useT();
  const sync = useFloorSync();
  const recent = useLoad(() => recentCards(), [sync.lastSent]);
  const rejected = sync.queue.filter((x) => x.status === "rejected");
  return (
    <div className="space-y-4">
      <Scanner onToken={(t) => go({ t })} />

      {sync.conflicts.length > 0 && (
        <div role="status" className="rounded-lg border-2 border-info bg-info-soft px-3 py-2 text-base text-ink">
          {t("floor.conflict", { n: sync.conflicts.length })}
          <button type="button" onClick={sync.dismissConflicts} className="ml-2 min-h-10 font-semibold underline">{t("floor.ok")}</button>
        </div>
      )}

      {rejected.length > 0 && (
        <Section title={t("floor.rejected")} count={rejected.length} tone="danger">
          <ul className="divide-y divide-line">
            {rejected.map((x) => (
              <li key={x.log.client_id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <span className="text-base text-ink">{x.log.note ?? x.log.voice_text ?? t("floor.log_entry")} <span className="text-sm text-danger">· {x.error}</span></span>
                <HoldButton data-testid="discard-hold" onConfirm={() => sync.remove(x.log.client_id)}>{t("floor.discard")}</HoldButton>
              </li>
            ))}
          </ul>
        </Section>
      )}

      <Section title={t("floor.recent")} count={recent.data?.length}>
        {recent.data == null ? <Skeleton className="h-12 w-full" /> : recent.data.length === 0 ? (
          <p className="text-base text-ink-muted">{t("floor.recent_empty")}</p>
        ) : (
          <ul className="grid gap-2 sm:grid-cols-2" aria-label={t("floor.recent")}>
            {recent.data.map(({ card }) => (
              <li key={card.machine.id}>
                <button type="button" onClick={() => go({ m: card.machine.id })}
                  className="flex min-h-14 w-full flex-col items-start justify-center rounded-lg border-2 border-ink/50 bg-surface px-3 py-2 text-left hover:bg-surface-sunken focus-visible:outline-3 focus-visible:outline-accent">
                  <span className="text-base font-semibold text-ink">{card.machine.name}</span>
                  <span className="text-sm text-ink-muted">
                    {t("floor.recent_line", {
                      line: card.machine.line_name,
                      faults: card.open_faults.length ? t("floor.open_faults", { n: card.open_faults.length }) : t("floor.no_faults"),
                      age: cacheAgeLabel(card.fetched_at, new Date(), t),
                    })}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </Section>
      <p className="text-sm text-ink-muted">
        {t("floor.need_labels")} <Link href="/floor/labels" className="font-semibold text-ink underline">{t("floor.print_labels")}</Link>
      </p>
    </div>
  );
}

function LogView({ machineId, tagId, fault, cause }: { machineId: string; tagId: string | null; fault: string | null; cause: number }) {
  const { t } = useT();
  const c = useLoad(async () => ({ hit: await cachedCard(machineId) }), [machineId]);
  if (!c.data && c.error == null) return <Skeleton className="h-28 w-full" />;
  const card = c.data?.hit?.card;
  const code = normCode(fault);
  const open = card?.open_faults.find((f) => normCode(f.fault_code) === code);
  const steps = card && fault && cause >= 0 ? rankCauses(card, code)[cause]?.steps ?? [] : [];
  return <LogWork machineId={machineId} machineName={card?.machine.name ?? t("floor.this_machine")} tagId={tagId}
    faultCode={fault ? code : null} steps={steps} openStop={open ? { title: open.title, startedAt: open.started_at } : null}
    onDone={() => go({ m: machineId, tag: tagId })} />;
}

function FloorInner() {
  const { t } = useT();
  const { locale, set } = useLocale();
  const q = useSearchParams();
  const token = q.get("t");
  const machine = q.get("m");
  const tag = q.get("tag");
  const log = q.get("log") === "1";
  const view = q.get("v");
  const fault = q.get("fault");
  const cause = Number(q.get("cause") ?? "-1");
  const back = useCallback(() => go({}), []);
  const sync = useFloorSync();

  return (
    <main data-bare-page className="min-h-screen bg-canvas text-ink"><BarePage />
      <div className="mx-auto max-w-5xl space-y-4 px-4 py-3">
        <nav className="flex items-center justify-between gap-3">
          {machine || token || view ? (
            <BigButton onClick={() => (log && fault ? go({ m: machine, tag, fault }) : log || fault ? go({ m: machine, tag }) : back())} aria-label={log || fault ? t("floor.back_machine_aria") : t("floor.back_scan_aria")}>
              ← {log || fault ? t("floor.nav_machine") : t("floor.nav_scan")}
            </BigButton>
          ) : <span className="text-lg font-bold">{t("floor.title")}</span>}
          <span className="flex items-center gap-1">
            <button type="button" lang={locale === "es" ? "en" : "es"} aria-label={t("lang.switch_aria")} onClick={() => set(locale === "es" ? "en" : "es")}
              className="min-h-12 px-2 text-sm font-semibold text-ink underline">{t("lang.switch")}</button>
            <Link href="/" className="min-h-12 content-center px-2 text-sm font-semibold text-ink-muted underline">{t("floor.leave")}</Link>
          </span>
        </nav>
        <SyncBar />
        <OfflineBanner logs={sync.pending} quietWhenOnline={!token && !machine && !view} />
        {token ? <Resolving key={token} token={token} />
          : machine && log ? <LogView key={`log-${machine}-${fault}`} machineId={machine} tagId={tag} fault={fault} cause={cause} />
          : machine && fault ? <FaultView key={`fault-${machine}-${fault}`} machineId={machine} code={fault}
              onLog={(i) => go({ m: machine, tag, log: "1", fault, cause: String(i) })} onBack={() => go({ m: machine, tag })} />
          : view === "ticket" ? <FloorNewTicket machineId={machine} onDone={() => (machine ? go({ m: machine, tag }) : go({}))} />
          : machine ? (
            <div className="space-y-4">
              <MachineCard key={machine} machineId={machine} onLog={() => go({ m: machine, tag, log: "1" })} onFault={(code) => go({ m: machine, tag, fault: code })} onBack={back} />
              <MachineTickets machineId={machine} onNew={() => go({ m: machine, tag, v: "ticket" })} />
            </div>
          )
          : view === "work" ? <MyPhone />
          : view === "board" ? <ShiftBoard />
          : view === "book" ? <LineBookList open={(m) => go({ m })} />
          : view === "scan" ? <ScanHome />
          : <FloorHome go={(v) => go({ v })} />}
      </div>
    </main>
  );
}

export function FloorApp() {
  return (
    <FloorOutboxProvider>
        <FloorSyncProvider>
          <FloorInner />
        </FloorSyncProvider>
      </FloorOutboxProvider>
  );
}
