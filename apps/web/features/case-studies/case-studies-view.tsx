"use client";
/** Settings > Case studies (brief 136): an ended pilot's measured results become a one-page case study. Only measured
 *  results with their data window and source are shown (rules.case_study); anonymized by default; the plant approves on
 *  a signed link, optionally with a quote in its own words; then it can be published, and withdrawn at any time. */
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, Select } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { CopyField, ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import {
  CASE_STUDIES_USE_API, createCaseStudy, downloadCaseStudyPdf, getCaseStudies, moveCaseStudy, patchCaseStudy, previewCaseStudy,
  sendCaseStudy,
} from "./api";
import { approvalLink, dateLabel, DEFAULT_LABEL, metricValue, sendChecks, sourceLabel, statusBadge, windowLabel } from "./logic";
import type { CaseStudies, CaseStudy, CaseStudyExcluded, CaseStudyMetric, CaseStudyPilot, CaseStudyPreview } from "./types";

const area = "w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-faint focus:border-accent-strong focus:outline-none focus:ring-2 focus:ring-accent/30";

function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  async function run(fn: () => Promise<unknown>) {
    setBusy(true); setError(null);
    try { await fn(); return true; } catch (e) { setError(e); return false; } finally { setBusy(false); }
  }
  return { busy, error, run, setError };
}

/* ---------- The measured results ---------- */
export function MetricList({ metrics, showSource = true }: { metrics: CaseStudyMetric[]; showSource?: boolean }) {
  return (
    <ul className="divide-y divide-line rounded-md border border-line" aria-label="Measured results">
      {metrics.map((m) => (
        <li key={m.key} className="grid gap-x-4 gap-y-0.5 px-3 py-2 text-sm sm:grid-cols-[1fr_auto]">
          <span className="text-ink">{m.label}</span>
          <span className="font-semibold tabular-nums text-ink sm:text-right">{metricValue(m)}</span>
          <span className="text-xs text-ink-muted sm:col-span-2">
            {windowLabel(m)}{showSource && m.source ? ` · ${sourceLabel(m.source)}` : ""}
          </span>
        </li>
      ))}
    </ul>
  );
}

function Excluded({ items }: { items: CaseStudyExcluded[] }) {
  if (!items.length) return null;
  return (
    <details className="rounded-md border border-line bg-surface-sunken px-3 py-2 text-sm">
      <summary className="cursor-pointer text-ink-muted">Left out ({items.length}): not measured, no data window, or too little data</summary>
      <ul className="mt-1.5 space-y-1">
        {items.map((e, i) => <li key={`${e.key}-${i}`}><span className="text-ink">{e.label}</span> <span className="text-ink-muted">: {e.reason}</span></li>)}
      </ul>
    </details>
  );
}

/* ---------- Build from an ended pilot ---------- */
function BuildCard({ pilot, onCreated }: { pilot: CaseStudyPilot; onCreated: () => void }) {
  const [preview, setPreview] = useState<CaseStudyPreview | null>(null);
  const [title, setTitle] = useState("");
  const [label, setLabel] = useState("");
  const act = useAction();
  return (
    <li className="space-y-3 px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-3 text-sm">
        <span className="text-ink">Pilot {dateLabel(pilot.start_date)} to {dateLabel(pilot.end_date)}
          <span className="ml-2 text-ink-muted">{pilot.studies === 0 ? "no case study yet" : `${pilot.studies} case ${pilot.studies === 1 ? "study" : "studies"}`}</span></span>
        {!preview && <Button size="sm" variant="primary" disabled={act.busy}
          onClick={() => act.run(async () => setPreview(await previewCaseStudy(pilot.plan_id)))}>Build a case study</Button>}
      </div>
      {preview && (
        <form className="space-y-3" onSubmit={(e) => {
          e.preventDefault();
          act.run(async () => { await createCaseStudy(pilot.plan_id, { title, summary: "", anonymized_label: label.trim() || null }); setPreview(null); setTitle(""); onCreated(); });
        }}>
          {preview.shown.length === 0
            ? <Notice tone="accent">No measured result can be shown yet. Confirm results on the pilot tracker, or wait for enough work orders.</Notice>
            : <MetricList metrics={preview.shown} />}
          <Excluded items={preview.excluded} />
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Title" hint="Use only numbers from the results above"><Input required maxLength={160} value={title} placeholder="Median time to fix fell from 6 to 2 hours" onChange={(e) => setTitle(e.target.value)} /></Field>
            <Field label="How the study names the plant" hint="Kind of plant and region, never the company"><Input maxLength={120} value={label} placeholder={`${DEFAULT_LABEL} (e.g. a packaging plant in the Southeast)`} onChange={(e) => setLabel(e.target.value)} /></Field>
          </div>
          <div className="flex gap-2">
            <Button type="submit" variant="primary" disabled={act.busy || !title.trim() || preview.shown.length === 0}>Create draft</Button>
            <Button variant="ghost" onClick={() => setPreview(null)}>Cancel</Button>
          </div>
        </form>
      )}
      {act.error != null && <ErrorNotice error={act.error} />}
    </li>
  );
}

function EndedPilots({ pilots, onCreated }: { pilots: CaseStudyPilot[]; onCreated: () => void }) {
  return (
    <Card>
      <CardHeader title="Ended pilots" subtitle="A case study shows only measured results, each with the dates it was measured over and its source. Estimates are left out." />
      {pilots.length === 0
        ? <div className="px-4 py-3"><EmptyState title="No ended pilot yet" body="When a pilot ends, build its case study here from the measured results." /></div>
        : <ul className="divide-y divide-line">{pilots.map((p) => <BuildCard key={p.plan_id} pilot={p} onCreated={onCreated} />)}</ul>}
    </Card>
  );
}

/* ---------- One study ---------- */
function StudyCard({ study, demo, onChanged }: { study: CaseStudy; demo: boolean; onChanged: () => void }) {
  const [s, setS] = useState(study);
  const [contact, setContact] = useState(study.contact_name ?? "");
  const [email, setEmail] = useState(study.contact_email ?? "");
  const [link, setLink] = useState<string | null>(null);
  const act = useAction();
  const draft = s.status === "draft";
  const badge = statusBadge(s.status);
  const why = draft ? sendChecks(s, contact, email) : [];
  const set = (k: keyof CaseStudy, v: unknown) => setS((x) => ({ ...x, [k]: v }));

  async function save() {
    const next = await patchCaseStudy(s.id, { title: s.title, summary: s.summary, anonymized: s.anonymized,
      anonymized_label: s.anonymized_label, plant_display_name: s.plant_display_name || null });
    setS(next);
    return next;
  }
  const step = (fn: () => Promise<CaseStudy>) => act.run(async () => { setS(await fn()); onChanged(); });

  return (
    <Card>
      <CardHeader title={<span className="flex flex-wrap items-center gap-2">{s.title} <Badge tone={badge.tone}>{badge.label}</Badge></span>}
        subtitle={s.status === "published" ? <>Published {dateLabel(s.published_at)} as <span className="font-medium text-ink">{s.who}</span>. Shown in the references library and on the customers page.</>
          : s.status === "withdrawn" ? <>Withdrawn {dateLabel(s.withdrawn_at)}. It is not shown anywhere.</>
          : s.status === "sent_for_approval" ? <>Sent to {s.contact_name} on {dateLabel(s.sent_at)}. The link works once, until {dateLabel(s.link_expires_at)}.</>
          : s.status === "approved" && s.approval ? <>Approved by {s.approval.approver_name} ({s.approval.approver_role}) on {dateLabel(s.approval.approved_at)}.</>
          : s.notice} />
      <div className="space-y-3 px-4 py-3">
        {s.change_request && draft && <Notice tone="accent">The plant asked for changes: {s.change_request}</Notice>}
        <MetricList metrics={s.metrics} />
        <Excluded items={s.excluded} />
        <Field label="Title"><Input value={s.title} maxLength={160} disabled={!draft} onChange={(e) => set("title", e.target.value)} /></Field>
        <Field label="Summary" hint="Plain words; only numbers from the measured results"><textarea className={area} rows={3} maxLength={1200} value={s.summary} disabled={!draft} onChange={(e) => set("summary", e.target.value)} /></Field>
        <fieldset className="grid gap-3 sm:grid-cols-[auto_1fr] sm:items-end" disabled={!draft}>
          <Field label="How the study names the plant">
            <Select value={s.anonymized ? "anon" : "named"} onChange={(e) => set("anonymized", e.target.value === "anon")}>
              <option value="anon">Anonymized</option>
              <option value="named">By name (the plant must approve it)</option>
            </Select>
          </Field>
          {s.anonymized
            ? <Field label="Anonymized label"><Input value={s.anonymized_label} maxLength={120} onChange={(e) => set("anonymized_label", e.target.value)} /></Field>
            : <Field label="Plant name to show"><Input value={s.plant_display_name ?? ""} maxLength={120} onChange={(e) => set("plant_display_name", e.target.value)} /></Field>}
        </fieldset>
        {s.quote_text && (
          <blockquote className="border-l-2 border-accent pl-3 text-sm text-ink">
            &ldquo;{s.quote_text}&rdquo;<span className="mt-0.5 block text-xs text-ink-muted">{s.quote_by}, in their own words, approved {dateLabel(s.quote_approved_at)}</span>
          </blockquote>
        )}
        {draft && (
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Who at the plant approves it"><Input value={contact} maxLength={120} placeholder="Name" onChange={(e) => setContact(e.target.value)} /></Field>
            <Field label="Their email" hint="Optional; send them the link yourself"><Input type="email" maxLength={200} value={email} onChange={(e) => setEmail(e.target.value)} /></Field>
          </div>
        )}
        {draft && why.length > 0 && <Notice tone="accent">{why[0]}</Notice>}
        {link && (
          <div className="space-y-1">
            <p className="text-sm font-medium text-ink">Approval link for the plant (shown once)</p>
            <CopyField label="Approval link for the plant" value={link} />
            <p className="text-xs text-ink-muted">Send it to {s.contact_name} yourself. It works once and expires {dateLabel(s.link_expires_at)}.</p>
          </div>
        )}
        {s.status === "approved" && demo && <Notice tone="info">This company runs on demo data, so its case studies cannot be published.</Notice>}
        <div className="flex flex-wrap gap-2">
          {draft && <Button disabled={act.busy} onClick={() => act.run(save)}>Save edits</Button>}
          {draft && <Button variant="primary" disabled={act.busy || why.length > 0} title={why[0] ?? ""}
            onClick={() => act.run(async () => {
              await save();
              const sent = await sendCaseStudy(s.id, contact.trim(), email.trim() || null);
              setS(sent.study);
              setLink(approvalLink(window.location.origin, sent.approval_path));
            })}>Send for approval</Button>}
          {s.status === "approved" && <Button variant="primary" disabled={act.busy || demo} onClick={() => step(() => moveCaseStudy(s.id, "publish"))}>Publish</Button>}
          {CASE_STUDIES_USE_API && <Button disabled={act.busy} onClick={() => act.run(() => downloadCaseStudyPdf(s.id))}>Download PDF</Button>}
          {s.status !== "withdrawn" && <Button variant="danger" disabled={act.busy} onClick={() => step(() => moveCaseStudy(s.id, "withdraw"))}>Withdraw</Button>}
        </div>
        {act.error != null && <ErrorNotice error={act.error} />}
      </div>
    </Card>
  );
}

/* ---------- Page ---------- */
function Loaded({ page, reload }: { page: CaseStudies; reload: () => void }) {
  return (
    <div className="space-y-4">
      <EndedPilots pilots={page.ended_pilots} onCreated={reload} />
      {page.studies.map((s) => <StudyCard key={`${s.id}:${s.updated_at}`} study={s} demo={page.demo_data} onChanged={reload} />)}
      <p className="text-xs text-ink-muted">{page.source}</p>
    </div>
  );
}

export function CaseStudiesView() {
  const page = useLoad(getCaseStudies, []);
  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-base font-semibold text-ink">Case studies</h2>
        <p className="mt-0.5 text-sm text-ink-muted">A one-page study from a pilot&apos;s measured results. Nothing is published until the plant approves it; withdraw it at any time.</p>
      </div>
      <p className="text-sm"><Link className="underline" href="/settings/case-studies/evidence">Build a case study from a verified fix or a project</Link></p>
      {!CASE_STUDIES_USE_API && <Notice tone="info">Sample data: one ended sample pilot. Studies built from demo data cannot be published.</Notice>}
      {page.error != null ? <ErrorNotice error={page.error} />
        : !page.data ? <ListSkeleton rows={4} label="Loading case studies" />
        : <Loaded page={page.data} reload={page.reload} />}
    </div>
  );
}
