"use client";
/**
 * "Fixes for this fault" (brief 108): one fixed ranking for a fault on this machine. OEM fault-code entries first,
 * then the plant's own fixes from resolved incidents, then manual pages, each saying why it ranks there
 * (rules.fault_rank, cited). Above it: bulletins that fix this fault, and the SOP to start. Read-only: nothing here
 * writes to the machine, and nothing here says a part fits.
 */
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Skeleton } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { StartSop } from "@/features/sops/embeds/start-sop";
import { decideBulletin, getFixes } from "./api";
import { ORIGIN_LABEL, TIER_LABEL, TIER_TONE, countsLine, groupByTier, orderedBulletins } from "./fixes-logic";
import type { BulletinAlert, RankedFix } from "./fixes-types";
import { Needs } from "@/features/write-access/needs";

const enc = encodeURIComponent;

function BulletinBanner({ b }: { b: BulletinAlert }) {
  const [state, setState] = useState<{ busy: boolean; done: string | null; error: unknown }>({ busy: false, done: null, error: null });
  async function decide(status: "acknowledged" | "dismissed") {
    setState({ busy: true, done: null, error: null });
    try { await decideBulletin(b.id, status); setState({ busy: false, done: status === "acknowledged" ? "Acknowledged" : "Dismissed", error: null }); }
    catch (error) { setState({ busy: false, done: null, error }); }
  }
  const urgent = b.bulletin.severity === "urgent";
  return (
    <section aria-label="Service bulletin" data-bulletin={b.id}
      className={urgent ? "rounded-lg border border-danger bg-danger-soft px-4 py-3" : "rounded-lg border border-info/30 bg-info-soft px-4 py-3"}>
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={urgent ? "danger" : "info"}>{urgent ? "Urgent bulletin" : "Service bulletin"}</Badge>
        <p className="text-sm font-semibold text-ink">{b.alert_text}</p>
      </div>
      <p className="mt-1 text-sm text-ink">
        {b.bulletin.oem}{b.bulletin.model ? ` ${b.bulletin.model}` : ""} · {b.bulletin.title}
        {b.bulletin.url && <> · <a href={b.bulletin.url} target="_blank" rel="noreferrer" className="font-medium text-accent-strong underline underline-offset-2">Read the bulletin</a></>}
      </p>
      {b.bulletin.action && <p className="mt-0.5 text-xs text-ink-muted">OEM action: {b.bulletin.action}</p>}
      <p className="mt-0.5 text-xs text-ink-muted">Matched by {b.matched_on === "model" ? "machine model" : `installed part ${b.catalog_number ?? ""}`}. A firmware change goes through your site&apos;s change process.</p>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        {state.done ? <span className="text-sm text-ink-muted" role="status">{state.done}</span> : <>
          <Needs action="plant_settings.maintenance"><Button size="sm" className="h-10 md:h-8" disabled={state.busy} onClick={() => decide("acknowledged")}>Acknowledge</Button>
          <Button size="sm" variant="ghost" className="h-10 md:h-8" disabled={state.busy} onClick={() => decide("dismissed")}>Does not apply</Button></Needs>
        </>}
        {state.error != null && <ErrorNotice error={state.error} className="text-xs" />}
      </div>
    </section>
  );
}

function FixRow({ f, machineId }: { f: RankedFix; machineId: string }) {
  return (
    <li className="px-4 py-3" data-fix-tier={f.tier}>
      <div className="flex flex-wrap items-baseline gap-2">
        <span className="font-mono text-xs text-ink-muted">{f.position}</span>
        <span className="text-sm font-semibold text-ink">{f.title}</span>
        {f.origin && <Badge tone={f.origin === "ai" ? "neutral" : "accent"}>{f.origin === "ai" ? "AI suggestion · confirmed by a person" : ORIGIN_LABEL[f.origin]}</Badge>}
        {f.tier === "plant" && <Badge tone="success">Fixed it {f.times_fixed}×</Badge>}
      </div>
      {f.detail && <p className="mt-0.5 text-sm text-ink">{f.detail}</p>}
      {f.quote && f.tier !== "manual" && <q className="mt-1 block font-mono text-xs text-ink-muted">{f.quote}</q>}
      <p className="mt-1 text-xs text-ink-muted"><span className="font-medium text-ink">Why here:</span> {f.reason}</p>
      <p className="text-xs text-ink-faint">
        Source: {f.tier === "plant" && f.incident_ids.length
          ? <Link className="text-accent-strong hover:underline" href={`/incidents/${enc(f.ref)}`}>{f.source}</Link>
          : f.document_id ? <Link className="text-accent-strong hover:underline" href={`/machines/${enc(machineId)}/manuals?doc=${enc(f.document_id)}${f.page ? `&page=${f.page}` : ""}`}>{f.source}</Link>
          : f.source}
      </p>
    </li>
  );
}

export function FixesPanel({ machineId, code }: { machineId: string; code: string }) {
  const got = useLoad(() => getFixes(machineId, code), [machineId, code]);
  return (
    <div className="space-y-3" aria-live="polite">
      {got.data && orderedBulletins(got.data.bulletins).map((b) => <BulletinBanner key={b.id} b={b} />)}
      <StartSop machineId={machineId} faultCode={code} />
      <Card>
        <CardHeader title={<>Fixes for <span className="font-mono">{got.data?.code ?? code}</span></>}
          subtitle={got.data ? countsLine(got.data) : "OEM entries first, then what fixed it here, then manual pages"}
          actions={<Badge tone="accent">Rule ranking</Badge>} />
        {got.error != null ? <div className="px-4 py-3"><ErrorNotice error={got.error} /></div>
          : !got.data ? <div className="space-y-2 px-4 py-3" aria-busy="true"><Skeleton className="h-12 w-full" /><Skeleton className="h-12 w-full" /><Skeleton className="h-12 w-2/3" /></div>
          : got.data.items.length === 0 ? (
            <p className="px-4 py-3 text-sm text-ink-muted">
              No OEM entry, recorded fix or manual page for this code yet. Read the machine&apos;s manual in the fault-code library, or ask below.
            </p>
          ) : (
            <div>
              {groupByTier(got.data.items).map((g) => (
                <section key={g.tier} aria-label={TIER_LABEL[g.tier]} className="border-t border-line first:border-t-0">
                  <h3 className="flex items-center gap-2 bg-surface-sunken px-4 py-1.5 text-xs font-semibold text-ink-muted">
                    <Badge tone={TIER_TONE[g.tier]}>{TIER_LABEL[g.tier]}</Badge>
                  </h3>
                  <ol className="divide-y divide-line">{g.items.map((f) => <FixRow key={`${f.tier}:${f.ref}:${f.position}`} f={f} machineId={machineId} />)}</ol>
                </section>
              ))}
              <details className="border-t border-line px-4 py-2 text-xs text-ink-muted">
                <summary className="cursor-pointer">How this is ranked ({got.data.policy_version})</summary>
                <p className="mt-1">{got.data.source}</p>
              </details>
            </div>
          )}
      </Card>
    </div>
  );
}
