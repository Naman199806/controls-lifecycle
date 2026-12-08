"use client";
import Link from "next/link";
import { useCallback, useMemo, useRef, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { JobProgress } from "@/components/ui/job-progress";
import {
  Badge, Button, Card, CardHeader, CatalogNo, EmptyState, Input, PageHeader, Stat, Table, Td, Th, cx,
} from "@/components/ui/primitives";
import { getLine, getMachine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import type { JobState } from "@/lib/types";
import { confirmManualPart, listManualParts, listManuals, rejectManualPart, uploadManual } from "./api";
import {
  confidencePct, confirmProblem, counts, displayPartNumber, fileProblem, fmtBytes, jobSummary, splitRows, trustLabel,
} from "./logic";
import { PageViewer } from "./page-viewer";
import type { Manual, ManualJobResult, ManualPart } from "./types";

const enc = encodeURIComponent;

function fmtDate(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString("en-US", { dateStyle: "medium" });
}

/** Machine sub-navigation. Overview is the existing machine page; Manuals is this tab. */
function MachineTabs({ machineId }: { machineId: string }) {
  const tab = "inline-flex h-10 items-center border-b-2 px-3 text-sm font-medium md:h-9";
  return (
    <nav aria-label="Machine sections" className="mb-5 flex gap-1 border-b border-line">
      <Link href={`/machines/${enc(machineId)}`} className={cx(tab, "border-transparent text-ink-muted hover:text-ink")}>Overview</Link>
      <Link href={`/machines/${enc(machineId)}/manuals`} aria-current="page" className={cx(tab, "border-accent text-ink")}>Manuals</Link>
      <Link href={`/machines/${enc(machineId)}/troubleshoot`} className={cx(tab, "border-transparent text-ink-muted hover:text-ink")}>Troubleshoot</Link>
      <Link href={`/machines/${enc(machineId)}/process`} className={cx(tab, "border-transparent text-ink-muted hover:text-ink")}>Process</Link>
    </nav>
  );
}

function SourceBadge({ r }: { r: ManualPart }) {
  if (r.status === "confirmed") return <Badge tone="success">Confirmed by a person</Badge>;
  if (r.origin === "ai") return <Badge tone="accent">{trustLabel(r)} · {confidencePct(r.confidence)}</Badge>;
  return <Badge>{trustLabel(r)}</Badge>;
}

function PageLink({ r, onOpen }: { r: ManualPart; onOpen: (r: ManualPart) => void }) {
  return (
    <button type="button" onClick={() => onOpen(r)}
      className="inline-flex min-h-10 items-center rounded-md px-1 text-sm font-medium text-accent-strong underline-offset-2 hover:underline md:min-h-0"
      aria-label={`Open page ${r.page} of the manual for ${r.part_number}`}>
      p. {r.page}
    </button>
  );
}

function Quote({ r }: { r: ManualPart }) {
  if (!r.quote) return <span className="text-xs text-ink-faint">No quoted line</span>;
  return <q className="block max-w-full truncate font-mono text-xs text-ink-muted" title={r.quote}>{r.quote.replace(/\s{2,}/g, "  ")}</q>;
}

type Decide = { confirm: (r: ManualPart, mfr: string) => Promise<void>; reject: (r: ManualPart, reason: string) => Promise<void> };

/** Confirm / reject controls for one pending row. Manufacturer input only when the manual names none. */
function Decision({ r, decide }: { r: ManualPart; decide: Decide }) {
  const [mfr, setMfr] = useState("");
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const problem = confirmProblem(r, mfr);
  const run = async (fn: () => Promise<void>) => {
    setBusy(true); setError(null);
    try { await fn(); } catch (e) { setError(e); } finally { setBusy(false); }
  };
  return (
    <div className="flex flex-col gap-2">
      {!r.manufacturer && r.quote && (
        <label className="flex flex-col gap-1 text-xs text-ink-muted">
          Manufacturer (the manual names none)
          <Input value={mfr} onChange={(e) => setMfr(e.target.value)} placeholder="e.g. Festo" className="md:h-8 md:w-40" />
        </label>
      )}
      {rejecting ? (
        <form className="flex flex-col gap-2" onSubmit={(e) => { e.preventDefault(); if (reason.trim()) void run(() => decide.reject(r, reason.trim())); }}>
          <label className="flex flex-col gap-1 text-xs text-ink-muted">
            Why reject it?
            <Input value={reason} onChange={(e) => setReason(e.target.value)} autoFocus maxLength={1000} placeholder="e.g. not a spare part" className="md:h-8 md:w-40" />
          </label>
          <div className="flex gap-2">
            <Button type="submit" size="sm" variant="danger" disabled={busy || !reason.trim()} className="h-10 md:h-7">Reject</Button>
            <Button size="sm" variant="ghost" onClick={() => setRejecting(false)} className="h-10 md:h-7">Cancel</Button>
          </div>
        </form>
      ) : (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" className="h-10 md:h-7" disabled={busy || problem != null} title={problem ?? undefined}
            onClick={() => void run(() => decide.confirm(r, mfr))}>Confirm</Button>
          <Button size="sm" className="h-10 md:h-7" disabled={busy} onClick={() => setRejecting(true)}>Reject</Button>
        </div>
      )}
      {error != null && <ErrorNotice error={error} />}
    </div>
  );
}

function ReviewTable({ rows, decide, onOpen }: { rows: ManualPart[]; decide: Decide; onOpen: (r: ManualPart) => void }) {
  return (
    <>
      <div className="hidden md:block">
        <Table>
          <thead><tr>
            <Th>Part number</Th><Th className="text-right">Qty</Th><Th>Manufacturer</Th><Th>Source</Th><Th>Evidence</Th><Th>Decision</Th>
          </tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id} className="align-top">
                <Td className="whitespace-nowrap align-top"><CatalogNo>{r.part_number}</CatalogNo><div className="text-xs text-ink-muted">{r.description ?? "—"}</div></Td>
                <Td className="text-right align-top tabular-nums">{r.quantity ?? "—"}</Td>
                <Td className="align-top">{r.manufacturer ?? <span className="text-ink-faint">Not named</span>}</Td>
                <Td className="align-top"><SourceBadge r={r} /></Td>
                <Td className="w-[22rem] max-w-[22rem] align-top"><PageLink r={r} onOpen={onOpen} /><Quote r={r} /></Td>
                <Td className="min-w-[12rem] align-top"><Decision r={r} decide={decide} /></Td>
              </tr>
            ))}
          </tbody>
        </Table>
      </div>
      <ul className="space-y-3 md:hidden">
        {rows.map((r) => (
          <li key={r.id}>
            <Card className="space-y-2 px-4 py-3">
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0"><CatalogNo>{r.part_number}</CatalogNo><div className="text-xs text-ink-muted">{r.description ?? "—"}</div></div>
                <span className="text-sm tabular-nums text-ink-muted">Qty {r.quantity ?? "—"}</span>
              </div>
              <div className="text-sm">{r.manufacturer ?? <span className="text-ink-faint">Manufacturer not named</span>}</div>
              <SourceBadge r={r} />
              <div><PageLink r={r} onOpen={onOpen} /><Quote r={r} /></div>
              <Decision r={r} decide={decide} />
            </Card>
          </li>
        ))}
      </ul>
    </>
  );
}

function SparesTable({ rows, onOpen }: { rows: ManualPart[]; onOpen: (r: ManualPart) => void }) {
  return (
    <>
      <div className="hidden md:block">
        <Table>
          <thead><tr><Th>Part number</Th><Th>Description</Th><Th className="text-right">Qty</Th><Th>Manufacturer</Th><Th>Source</Th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <Td className="whitespace-nowrap"><CatalogNo>{displayPartNumber(r)}</CatalogNo></Td>
                <Td>{r.description ?? "—"}</Td>
                <Td className="text-right tabular-nums">{r.quantity ?? "—"}</Td>
                <Td>{r.manufacturer}</Td>
                <Td><span className="flex items-center gap-2 whitespace-nowrap"><Badge tone="success">Confirmed by a person</Badge><PageLink r={r} onOpen={onOpen} /></span></Td>
              </tr>
            ))}
          </tbody>
        </Table>
      </div>
      <ul className="space-y-2 md:hidden">
        {rows.map((r) => (
          <li key={r.id}>
            <Card className="flex items-start justify-between gap-3 px-4 py-3">
              <div className="min-w-0">
                <CatalogNo>{displayPartNumber(r)}</CatalogNo>
                <div className="text-xs text-ink-muted">{r.description ?? "—"} · {r.manufacturer}</div>
              </div>
              <div className="flex flex-col items-end text-sm tabular-nums">Qty {r.quantity ?? "—"}<PageLink r={r} onOpen={onOpen} /></div>
            </Card>
          </li>
        ))}
      </ul>
    </>
  );
}

function ManualsList({ manuals }: { manuals: Manual[] }) {
  return (
    <ul className="divide-y divide-line">
      {manuals.map((m) => (
        <li key={m.document_id} className="px-4 py-3 text-sm">
          <div className="truncate font-medium text-ink" title={m.filename ?? undefined}>{m.filename ?? "Manual"}</div>
          <div className="text-xs text-ink-muted tabular-nums">
            {fmtBytes(m.size_bytes)} · {fmtDate(m.created_at)} · {m.confirmed} confirmed · {m.proposed} to review{m.rejected ? ` · ${m.rejected} rejected` : ""}
          </div>
        </li>
      ))}
    </ul>
  );
}

export function ManualsView({ machineId }: { machineId: string }) {
  const ctx = useLoad(async () => {
    const machine = await getMachine(machineId);
    const line = await getLine(machine.line_id);
    return { machine, line, plant: await getPlant(line.plant_id) };
  }, [machineId]);
  const manuals = useLoad(() => listManuals(machineId), [machineId]);
  const parts = useLoad(() => listManualParts(machineId), [machineId]);
  const [job, setJob] = useState<JobState | null>(null);
  const [upload, setUpload] = useState<{ result?: ManualJobResult; error?: unknown; filename?: string }>({});
  const [open, setOpen] = useState<ManualPart | null>(null);
  const [rows, setRows] = useState<ManualPart[] | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const all = rows ?? parts.data ?? null;
  const split = useMemo(() => splitRows(all ?? []), [all]);
  const n = useMemo(() => counts(all ?? []), [all]);
  const busy = job === "queued" || job === "running";
  const closeViewer = useCallback(() => setOpen(null), []);
  const filenameOf = (docId: string | null) => manuals.data?.find((m) => m.document_id === docId)?.filename ?? null;

  function replace(updated: ManualPart) {
    setRows((cur) => (cur ?? parts.data ?? []).map((r) => (r.id === updated.id ? updated : r)));
    manuals.reload();
  }
  const decide: Decide = {
    confirm: async (r, mfr) => replace(await confirmManualPart(machineId, r.id, mfr)),
    reject: async (r, reason) => replace(await rejectManualPart(machineId, r.id, reason)),
  };

  async function onFile(file: File) {
    const problem = fileProblem(file);
    setJob(null); setOpen(null);
    if (problem) { setUpload({ error: new Error(problem), filename: file.name }); return; }
    setUpload({ filename: file.name });
    try {
      const result = await uploadManual(machineId, file, { onState: setJob });
      setUpload({ result, filename: file.name });
      setRows(null); parts.reload(); manuals.reload();
    } catch (error) { setUpload({ error, filename: file.name }); }
  }

  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={8} label="Loading machine" />;
  const { machine, line, plant } = ctx.data;
  const hasAny = (all?.length ?? 0) > 0;
  const uploadButton = (
    <Button variant="primary" className="h-10" disabled={busy} onClick={() => fileInput.current?.click()}>
      {busy ? "Reading manual…" : "Upload manual"}
    </Button>
  );

  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${enc(plant.id)}` },
        { label: line.name, href: `/lines/${enc(line.id)}` },
        { label: machine.name, href: `/machines/${enc(machine.id)}` },
        { label: "Manuals" },
      ]} />
      <PageHeader
        title={machine.name}
        eyebrow={<>{line.name} · {plant.name}</>}
        description="OEM manuals and spare-parts lists. Parts tables are read by fixed rules; other lines are suggested by AI. A person confirms every row before it joins the spare-parts list."
        actions={<>
          <input ref={fileInput} type="file" className="sr-only" aria-label="Manual PDF" accept=".pdf,application/pdf" disabled={busy}
            onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void onFile(f); }} />
          {uploadButton}
        </>}
      />
      <MachineTabs machineId={machine.id} />

      <div className="space-y-6">
        {(job || upload.result || upload.error != null) && (
          <Card className="space-y-2 px-4 py-3" aria-live="polite">
            <p className="text-xs text-ink-muted">
              {upload.filename ? <span className="font-medium text-ink">{upload.filename}</span> : null} · PDF up to 25 MB. Only the text is read; scripts in the file are never run.
            </p>
            <JobProgress state={job} />
            {upload.result && (
              <ul className="space-y-0.5 text-sm text-ink">
                {jobSummary(upload.result).map((s) => <li key={s}>{s}</li>)}
              </ul>
            )}
            {upload.error != null && <ErrorNotice error={upload.error} />}
          </Card>
        )}

        {all && hasAny && (
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <Stat label="Spare parts" value={n.spares} hint="Confirmed by a person" />
            <Stat label="To review" value={n.pending} tone={n.pending ? "accent" : undefined} />
            <Stat label="From parts tables" value={n.fromTables} hint="Read by fixed rules" />
            <Stat label="AI suggestions" value={n.aiSuggestions} hint="Each quotes its page" />
          </div>
        )}

        <div className="min-w-0 space-y-6">
            {parts.error != null && !all ? <ErrorNotice error={parts.error} /> : !all ? <SkeletonRows rows={6} label="Loading parts" /> : !hasAny ? (
              <EmptyState title="No manuals yet"
                body="Upload the OEM manual or spare-parts list (PDF) for this machine. Its parts tables become a reviewable list of spares, each row citing its page."
                action={uploadButton} />
            ) : (
              <>
                <section aria-labelledby="review-h" className="space-y-3">
                  <h2 id="review-h" className="text-sm font-semibold text-ink">To review <span className="font-normal text-ink-muted">· AI suggestions first</span></h2>
                  {split.pending.length === 0
                    ? <p className="text-sm text-ink-muted">Nothing left to review. New uploads add rows here.</p>
                    : <ReviewTable rows={split.pending} decide={decide} onOpen={setOpen} />}
                </section>
                <section aria-labelledby="spares-h" className="space-y-3">
                  <h2 id="spares-h" className="text-sm font-semibold text-ink">Spare-parts list <span className="font-normal text-ink-muted">· {split.spares.length} catalog parts</span></h2>
                  {split.spares.length === 0
                    ? <p className="text-sm text-ink-muted">Confirm rows above to build this machine&apos;s spare-parts list.</p>
                    : <SparesTable rows={split.spares} onOpen={setOpen} />}
                </section>
                {split.rejected.length > 0 && (
                  <p className="text-xs text-ink-muted">{split.rejected.length} row{split.rejected.length === 1 ? "" : "s"} rejected and kept out of the list.</p>
                )}
              </>
            )}
          <Card>
              <CardHeader title="Manuals" subtitle="Read only. Nothing is written to the machine." />
              {manuals.error != null ? <div className="px-4 py-3"><ErrorNotice error={manuals.error} /></div>
                : !manuals.data ? <div className="px-4 py-3"><SkeletonRows rows={2} /></div>
                : manuals.data.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">No manuals uploaded yet.</p>
                : <ManualsList manuals={manuals.data} />}
          </Card>
        </div>
      </div>
      {open && <PageViewer key={open.id} machineId={machine.id} part={open} filename={filenameOf(open.document_id)} onClose={closeViewer} />}
    </div>
  );
}
