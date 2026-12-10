"use client";
/** Admin › Go live (brief 138): the go-live doctor as a checklist. Every check the live stack needs, pass or fail, with
 *  the exact fix. Platform admins only. Values are never shown: the API sends names and results, nothing else.
 *  "Copy diagnosis" copies the names and results (no fixes, no values), safe to paste anywhere. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, PageHeader, Stat } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import { getDoctor } from "./api";
import { diagnosisText, groupChecks, headline, nextFix } from "./logic";
import type { DoctorCheck, DoctorReport } from "./types";

function Mark({ ok }: { ok: boolean }) {
  return ok ? (
    <svg aria-hidden viewBox="0 0 16 16" className="mt-0.5 size-4 shrink-0 fill-none stroke-success stroke-2"><path d="M3.5 8.5l3 3 6-7" /></svg>
  ) : (
    <svg aria-hidden viewBox="0 0 16 16" className="mt-0.5 size-4 shrink-0 fill-none stroke-danger stroke-2"><path d="M4 4l8 8M12 4l-8 8" /></svg>
  );
}

function CheckRow({ c }: { c: DoctorCheck }) {
  return (
    <li className="flex items-start gap-3 px-4 py-2.5">
      <Mark ok={c.ok} />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
          <span className="font-mono text-[13px] text-ink">{c.name}</span>
          <span className={c.ok ? "text-sm text-ink-muted" : "text-sm font-medium text-danger"}>
            <span className="sr-only">{c.ok ? "Pass: " : "Fail: "}</span>{c.detail}
          </span>
        </div>
        {!c.ok && c.fix && <p className="mt-1 text-sm text-ink"><span className="font-medium">Fix: </span>{c.fix}</p>}
      </div>
    </li>
  );
}

function CheckList({ title, subtitle, checks }: { title: string; subtitle: string; checks: DoctorCheck[] }) {
  const failing = checks.filter((c) => !c.ok).length;
  return (
    <Card aria-label={title}>
      <CardHeader title={title} subtitle={subtitle}
        actions={<Badge tone={failing ? "danger" : "success"}>{failing ? `${failing} to fix` : "All pass"}</Badge>} />
      <ul className="divide-y divide-line">{checks.map((c) => <CheckRow key={c.key} c={c} />)}</ul>
    </Card>
  );
}

function CopyDiagnosis({ r }: { r: DoctorReport }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  const [shown, setShown] = useState<string | null>(null);
  async function copy() {
    const text = diagnosisText(r, new Date());
    try {
      await navigator.clipboard.writeText(text);
      setState("copied");
      setShown(null);
    } catch {
      setState("failed");                 // clipboard blocked: show it to select by hand
      setShown(text);
    }
    window.setTimeout(() => setState("idle"), 2500);
  }
  return (
    <div className="space-y-2">
      <Button onClick={copy}>{state === "copied" ? "Diagnosis copied" : "Copy diagnosis"}</Button>
      <span role="status" aria-live="polite" className="sr-only">{state === "copied" ? "Diagnosis copied" : ""}</span>
      {shown && (
        <textarea readOnly value={shown} rows={6} aria-label="Diagnosis" onFocus={(e) => e.currentTarget.select()}
          className="block w-full rounded-md border border-line bg-surface-sunken px-2 py-1 font-mono text-xs text-ink" />
      )}
    </div>
  );
}

export function GoLivePanel() {
  const [tick, setTick] = useState(0);
  const doc = useLoad(async () => ({ report: await getDoctor(), at: tick }), [tick]);
  const r = doc.data?.report ?? null;
  const busy = doc.error == null && doc.data?.at !== tick;   // the first run, or a re-run still going
  return (
    <div className="mx-auto max-w-[1100px] space-y-4">
      <PageHeader eyebrow="Admin" title="Go live"
        description="Every check the live stack needs, in the order to fix them. Names and results only: no value is ever shown. Follow docs/runbooks/go-live.md, then come back here until everything is green."
        actions={
          <div className="flex flex-wrap items-start gap-2">
            {r && <CopyDiagnosis r={r} />}
            <Button variant="primary" onClick={() => setTick((t) => t + 1)} disabled={busy}>{busy ? "Running checks" : "Run again"}</Button>
          </div>
        } />
      {!API_CONFIGURED && (
        <p className="rounded-md border border-line bg-surface-sunken px-3 py-2 text-sm text-ink-muted">
          Sample data: this site is not connected to an API, so the list below is an example of a half-finished setup.
        </p>
      )}
      {doc.error != null ? <ErrorNotice error={doc.error} /> : !r ? <SkeletonRows rows={8} label="Running the checks" /> : <Report r={r} />}
    </div>
  );
}

function Report({ r }: { r: DoctorReport }) {
  const g = groupChecks(r.checks);
  const next = nextFix(r);
  return (
    <>
      <div className="grid gap-3 sm:grid-cols-3">
        <Stat label="Status" value={r.ok ? "Ready" : "Not yet"} tone={r.ok ? undefined : "danger"} hint={headline(r)} />
        <Stat label="Passing" value={`${r.passed} / ${r.checks.length}`} />
        <Stat label="Fix next" value={<span className="block break-all font-mono text-base">{next ? next.name : "Nothing"}</span>} tone={next ? "accent" : undefined}
          hint={next ? next.detail : "Run the deploy workflow; it ends with this same check."} />
      </div>
      <CheckList title="Settings on the API host" subtitle="Each variable is present or missing. Values stay in the host's dashboard." checks={g.env} />
      <CheckList title="Live services" subtitle="Database, migrations, sign-in keys, storage, jobs, CORS and the web build" checks={g.services} />
    </>
  );
}
