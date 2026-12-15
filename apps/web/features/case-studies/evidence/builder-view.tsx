"use client";
/** Settings > Case studies > Build from evidence (brief 215): pick a verified fix or a project, see exactly which shifts
 *  would be compared (or why we refuse), build the draft, send it to the plant's named approver, export once approved. */
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, Select } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { CopyField, ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import { dateLabel } from "../logic";
import { MetricList } from "../case-studies-view";
import {
  createEvidenceStudy, deleteEvidenceStudy, EVIDENCE_USES_SAMPLE, getEvidenceSources, listEvidenceStudies, reopenEvidenceStudy, saveEvidenceStudy,
  sendEvidenceStudy,
} from "./api";
import { buildResult, exportBlocker, MIN_TRUSTED_SHIFTS, selectWindows, sendBlockers } from "./logic";
import { StudyView } from "./study-view";
import type { EvidenceSource, EvidenceStudy } from "./types";

const area = "w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-faint focus:border-accent-strong focus:outline-none focus:ring-2 focus:ring-accent/30";
export const APPROVE_PATH = "/settings/case-studies/approve/evidence";
export const EXPORT_PATH = "/settings/case-studies/export";
const MAX_LOGO = 200_000;

function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  async function run(fn: () => Promise<unknown>) {
    setBusy(true); setError(null);
    try { await fn(); return true; } catch (e) { setError(e); return false; } finally { setBusy(false); }
  }
  return { busy, error, run };
}

function SourceCard({ src, onBuilt }: { src: EvidenceSource; onBuilt: () => void }) {
  const act = useAction();
  const sel = selectWindows(src);
  const result = sel.ok ? buildResult(src, sel) : null;
  return (
    <li className="space-y-2 px-4 py-3" aria-label={src.title}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-sm text-ink"><Badge tone="neutral">{src.kind === "fix" ? "Verified fix" : "Project"}</Badge> <span className="ml-1 font-medium">{src.title}</span>
          <span className="ml-2 text-ink-muted">done {dateLabel(src.done_at)}</span></span>
        {result && <Button size="sm" variant="primary" disabled={act.busy} onClick={() => act.run(async () => { await createEvidenceStudy(src); onBuilt(); })}>Build a case study</Button>}
      </div>
      {sel.ok && result ? (
        <>
          <p className="text-xs text-ink-muted">
            {result.before.shifts} trusted shifts before ({dateLabel(result.before.start)} to {dateLabel(result.before.end)}) against {result.after.shifts} after ({dateLabel(result.after.start)} to {dateLabel(result.after.end)}), shift pattern {sel.pattern}
            {sel.product ? `, product ${sel.product}` : sel.product_matched ? "" : ", all products"}.
          </p>
          <MetricList metrics={result.metrics} showSource={false} />
        </>
      ) : !sel.ok ? (
        <Notice tone="accent" role="status">Cannot build a case study yet (each window needs {MIN_TRUSTED_SHIFTS} shifts of trusted data). {sel.refusals.join(" ")}</Notice>
      ) : null}
      {act.error != null && <ErrorNotice error={act.error} />}
    </li>
  );
}

function StudyCard({ study, onChanged }: { study: EvidenceStudy; onChanged: () => void }) {
  const [s, setS] = useState(study);
  const [link, setLink] = useState<string | null>(null);
  const act = useAction();
  const draft = s.status === "draft";
  const why = draft ? sendBlockers(s) : [];
  const set = <K extends keyof EvidenceStudy>(k: K, v: EvidenceStudy[K]) => setS((x) => ({ ...x, [k]: v }));
  const step = (fn: () => Promise<EvidenceStudy | void>) => act.run(async () => { const n = await fn(); if (n) setS(n); onChanged(); });
  const blocked = exportBlocker(s);
  const badge = draft ? { tone: "neutral" as const, label: "Draft, private" } : s.status === "awaiting_approval" ? { tone: "info" as const, label: `Waiting for ${s.approver_name}` } : { tone: "success" as const, label: "Approved" };

  function pickLogo(file: File | undefined) {
    if (!file) return;
    if (!/^image\/(png|jpeg|svg\+xml)$/.test(file.type) || file.size > MAX_LOGO) { act.run(async () => { throw new Error("A logo must be a PNG, JPEG or SVG under 200 KB."); }); return; }
    const rd = new FileReader();
    rd.onload = () => set("logo", { name: file.name, data_url: String(rd.result) });
    rd.readAsDataURL(file);
  }

  return (
    <Card>
      <CardHeader title={<span className="flex flex-wrap items-center gap-2">{s.title || "Untitled"} <Badge tone={badge.tone}>{badge.label}</Badge></span>}
        subtitle={`From ${s.source_kind === "fix" ? "the verified fix" : "the project"}: ${s.source_title}`} />
      <div className="space-y-3 px-4 py-3">
        {draft ? (
          <>
            <StudyView study={s} />
            <Field label="Title"><Input value={s.title} maxLength={160} onChange={(e) => set("title", e.target.value)} /></Field>
            <Field label="Summary" hint="Plain words; only numbers from the measured results; nothing per year unless 12 months were measured">
              <textarea className={area} rows={4} maxLength={1200} value={s.summary} onChange={(e) => set("summary", e.target.value)} /></Field>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="How the study names the plant">
                <Select value={s.anonymised ? "anon" : "named"} onChange={(e) => set("anonymised", e.target.value === "anon")}>
                  <option value="anon">Anonymised</option><option value="named">By name (the plant must approve it)</option>
                </Select></Field>
              {s.anonymised
                ? <Field label="Anonymised label"><Input value={s.anon_label} maxLength={120} onChange={(e) => set("anon_label", e.target.value)} /></Field>
                : <Field label="Plant name to show"><Input value={s.plant_name} maxLength={120} onChange={(e) => set("plant_name", e.target.value)} /></Field>}
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Who at the plant approves it" hint="Only this person can approve"><Input value={s.approver_name} maxLength={120} onChange={(e) => set("approver_name", e.target.value)} /></Field>
              <Field label="Plant logo (optional)" hint="Shown only if the plant uploads it and approves it">
                <input type="file" accept="image/png,image/jpeg,image/svg+xml" className="text-sm" aria-label="Plant logo" onChange={(e) => pickLogo(e.target.files?.[0])} /></Field>
            </div>
            {s.logo && <p className="text-xs text-ink-muted">Logo: {s.logo.name} <button className="underline" onClick={() => set("logo", null)}>remove</button></p>}
            {why.length > 0 && <Notice tone="accent">{why[0]}</Notice>}
          </>
        ) : (
          <StudyView study={s} approvedLine={s.approval ? `Approved by ${s.approval.approver_role} on ${dateLabel(s.approval.approved_at.slice(0, 10))}` : undefined} />
        )}
        {s.status === "awaiting_approval" && (
          <div className="space-y-1">
            <p className="text-sm font-medium text-ink">Approval link for {s.approver_name}</p>
            <CopyField label="Approval link" value={link ?? `${typeof window === "undefined" ? "" : window.location.origin}${APPROVE_PATH}?id=${encodeURIComponent(s.id)}`} />
            <p className="text-xs text-ink-muted">They approve these exact words and numbers. Any edit afterwards means they must approve again.</p>
          </div>
        )}
        {s.status === "approved" && blocked && <Notice tone="accent">{blocked}</Notice>}
        <div className="flex flex-wrap gap-2">
          {draft && <Button disabled={act.busy} onClick={() => step(() => saveEvidenceStudy(s))}>Save edits</Button>}
          {draft && <Button variant="primary" disabled={act.busy || why.length > 0} title={why[0] ?? ""}
            onClick={() => step(async () => { const n = await sendEvidenceStudy(s); setLink(`${window.location.origin}${APPROVE_PATH}?id=${encodeURIComponent(n.id)}`); return n; })}>Send for approval</Button>}
          {!draft && <Button disabled={act.busy} onClick={() => step(() => reopenEvidenceStudy(s.id))}>Edit again</Button>}
          {s.status === "approved" && !blocked && <Link className="inline-flex items-center rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-white" href={`${EXPORT_PATH}?id=${encodeURIComponent(s.id)}`}>Export (PDF and web page)</Link>}
          <Button variant="danger" disabled={act.busy} onClick={() => step(() => deleteEvidenceStudy(s.id))}>Delete</Button>
        </div>
        {act.error != null && <ErrorNotice error={act.error} />}
      </div>
    </Card>
  );
}

export function EvidenceBuilderView() {
  const sources = useLoad(getEvidenceSources, []);
  const studies = useLoad(listEvidenceStudies, []);
  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-base font-semibold text-ink">Build a case study from evidence</h2>
        <p className="mt-0.5 text-sm text-ink-muted">Pick a verified fix or a finished project. The before and after shifts, the data trust and the reason coverage are shown, and nothing is built from under {MIN_TRUSTED_SHIFTS} trusted shifts a side. A draft is private until the plant&apos;s named approver approves the exact text and numbers.</p>
        <p className="mt-1 text-sm"><Link className="underline" href="/settings/case-studies">Back to pilot case studies</Link></p>
      </div>
      {EVIDENCE_USES_SAMPLE && <Notice tone="info">Sample data: synthetic shifts for a sample plant. Nothing here is a customer result.</Notice>}
      <Card>
        <CardHeader title="Verified fixes and projects" subtitle="Each shows the shifts that would be compared, or why it cannot be built yet." />
        {sources.error != null ? <div className="px-4 py-3"><ErrorNotice error={sources.error} /></div>
          : !sources.data ? <div className="px-4 py-3"><ListSkeleton rows={3} label="Loading evidence" /></div>
          : sources.data.length === 0 ? <div className="px-4 py-3"><EmptyState title="No verified fix or project yet" body="When a fix is marked done and checked (brief 185) or a project finishes, build its case study here." /></div>
          : <ul className="divide-y divide-line">{sources.data.map((s) => <SourceCard key={s.id} src={s} onBuilt={studies.reload} />)}</ul>}
      </Card>
      {studies.data?.map((s) => <StudyCard key={`${s.id}:${s.status}:${s.approval?.approved_at ?? ""}`} study={s} onChanged={studies.reload} />)}
    </div>
  );
}
