"use client";
/** One SOP or one-point lesson: header with review actions, print and phone view; the document (hazards and PPE
 *  first, tools, parts with availability, ordered steps with photos, cautions); the safety check from rules.sop;
 *  sign-offs and history. Drafts are editable; AI-drafted items are marked until a person changes them. */
import Link from "next/link";
import { useState } from "react";
import { Badge, Button, ButtonLink, Card, CardHeader, EmptyState, Field, Input, Select, cx } from "@/components/ui/primitives";
import { PartAvailability } from "@/features/parts/part-availability";
import { API_CONFIGURED } from "@/lib/api";
import { OFFLINE_CHECK, downloadPdf, saveSop, setSopStatus } from "./api";
import { CheckPanel, KindBadge, OriginTag, StatusBadge, TextArea } from "./bits";
import {
  STATUS_LABEL, STEP_KINDS, STEP_LABEL, addStep, formatUtc, insertLotoBeforeWork, itemOrigin, linesOf, moveStep,
  photoHref, removeStep, sameDoc, statusActions, stepIssues, updateStep, type StatusAction,
} from "./logic";
import { Signoffs } from "./signoffs";
import type { Hazard, HazardKind, Sop, SopDoc, Step } from "./types";
import { PartChip } from "@/components/parts/part-chip";
import { Needs } from "@/features/write-access/needs";

const HAZARD_KINDS: HazardKind[] = ["electrical", "mechanical", "pinch", "crush", "cut", "pneumatic", "hydraulic",
  "stored_energy", "thermal", "chemical", "fall", "noise", "other"];
type Tab = "procedure" | "signoffs" | "history";

function StepCard({ sop, step, index, base, editable, onChange, onMove, onRemove, count }: {
  sop: Sop; step: Step; index: number; base: Step | undefined; editable: boolean; count: number;
  onChange: (s: Partial<Step>) => void; onMove: (by: -1 | 1) => void; onRemove: () => void;
}) {
  const issues = stepIssues(sop, index);
  const loto = step.kind === "isolate";
  return (
    <li id={`step-${step.id}`} className={cx("rounded-lg border bg-surface px-3 py-3", issues.some((i) => i.blocking) ? "border-danger" : loto ? "border-accent" : "border-line")}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="inline-flex size-7 items-center justify-center rounded-full bg-surface-sunken text-sm font-semibold tabular-nums">{index + 1}</span>
        {editable ? (
          <>
            <label className="sr-only" htmlFor={`kind-${step.id}`}>Step kind</label>
            <Select id={`kind-${step.id}`} className="h-9 w-44" value={step.kind} onChange={(e) => onChange({ kind: e.target.value as Step["kind"] })}>
              {STEP_KINDS.map((k) => <option key={k} value={k}>{STEP_LABEL[k]}</option>)}
            </Select>
          </>
        ) : <Badge tone={loto ? "accent" : step.kind === "verify" ? "success" : "neutral"}>{STEP_LABEL[step.kind]}</Badge>}
        <OriginTag origin={itemOrigin(sop, `steps[${index}]`, step, base)} cites={step.cites} />
        {editable && (
          <span className="ml-auto flex gap-1">
            <Button size="sm" variant="ghost" aria-label={`Move step ${index + 1} up`} disabled={index === 0} onClick={() => onMove(-1)}>↑</Button>
            <Button size="sm" variant="ghost" aria-label={`Move step ${index + 1} down`} disabled={index === count - 1} onClick={() => onMove(1)}>↓</Button>
            <Button size="sm" variant="ghost" aria-label={`Remove step ${index + 1}`} onClick={onRemove}>Remove</Button>
          </span>
        )}
      </div>
      <div className="mt-2 space-y-2">
        {editable ? (
          <>
            <label className="sr-only" htmlFor={`text-${step.id}`}>Step {index + 1}</label>
            <TextArea id={`text-${step.id}`} value={step.text} placeholder="What to do, in plain words" onChange={(e) => onChange({ text: e.target.value })} />
            <Input aria-label={`Caution for step ${index + 1}`} value={step.caution} placeholder="Caution (optional)" onChange={(e) => onChange({ caution: e.target.value })} />
          </>
        ) : (
          <>
            <p className="text-sm text-ink">{step.text}</p>
            {step.caution && <p className="rounded-md bg-danger-soft px-2.5 py-1.5 text-xs text-danger">Caution: {step.caution}</p>}
          </>
        )}
        {step.photo && (
          <Link href={photoHref(step.photo.incident_id, step.photo.event_id)} className="inline-flex items-center gap-2 rounded-md border border-line bg-surface-sunken px-2.5 py-1.5 text-xs text-ink-muted hover:text-ink">
            <span aria-hidden>▣</span> Photo from the incident: {step.photo.caption || "open"}
          </Link>
        )}
        {issues.map((i, n) => (
          <p key={n} className={cx("text-xs", i.blocking ? "text-danger" : "text-ink-muted")}>{i.message}</p>
        ))}
      </div>
    </li>
  );
}

function ListField({ label, hint, values, editable, onChange, empty }: {
  label: string; hint?: string; values: string[]; editable: boolean; onChange: (v: string[]) => void; empty: string;
}) {
  const [text, setText] = useState(values.join("\n"));
  const [base, setBase] = useState(values);
  if (base !== values && linesOf(text).join("\n") !== values.join("\n")) { setBase(values); setText(values.join("\n")); }
  if (!editable) {
    return (
      <div>
        <p className="text-xs font-medium text-ink-muted">{label}</p>
        {values.length ? <ul className="mt-1 list-disc space-y-0.5 pl-5 text-sm">{values.map((v, i) => <li key={i}>{v}</li>)}</ul>
          : <p className="mt-1 text-sm text-ink-faint">{empty}</p>}
      </div>
    );
  }
  return (
    <Field label={label} hint={hint}>
      <TextArea value={text} onChange={(e) => { setText(e.target.value); onChange(linesOf(e.target.value)); }} placeholder="One per line" />
    </Field>
  );
}

function HazardsCard({ sop, doc, base, editable, onChange }: { sop: Sop; doc: SopDoc; base: SopDoc; editable: boolean; onChange: (d: SopDoc) => void }) {
  const issue = sop.check.issues.find((i) => i.code === "no_hazards" || i.code === "no_ppe");
  const setH = (i: number, patch: Partial<Hazard>) => onChange({ ...doc, hazards: doc.hazards.map((h, n) => (n === i ? { ...h, ...patch } : h)) });
  return (
    <Card className={issue ? "border-danger" : undefined}>
      <CardHeader title="Before you start" subtitle="Hazards and PPE come first. No approval without them." />
      <div className="grid gap-4 px-4 py-3 md:grid-cols-2">
        <div className="space-y-2">
          <p className="text-xs font-medium text-ink-muted">Hazards</p>
          {doc.hazards.length === 0 && <p className="text-sm text-danger">No hazards listed.</p>}
          <ul className="space-y-2">
            {doc.hazards.map((h, i) => (
              <li key={i} className="flex flex-wrap items-start gap-2">
                {editable ? (
                  <>
                    <Select aria-label={`Hazard ${i + 1} kind`} className="h-9 w-36" value={h.kind} onChange={(e) => setH(i, { kind: e.target.value as HazardKind })}>
                      {HAZARD_KINDS.map((k) => <option key={k} value={k}>{k.replace("_", " ")}</option>)}
                    </Select>
                    <Input aria-label={`Hazard ${i + 1}`} className="min-w-0 flex-1" value={h.text} onChange={(e) => setH(i, { text: e.target.value })} />
                    <Button size="sm" variant="ghost" onClick={() => onChange({ ...doc, hazards: doc.hazards.filter((_, n) => n !== i) })}>Remove</Button>
                  </>
                ) : (
                  <span className="text-sm"><Badge tone="danger">{h.kind.replace("_", " ")}</Badge> {h.text}</span>
                )}
                <OriginTag origin={itemOrigin(sop, `hazards[${i}]`, h, base.hazards[i])} cites={h.cites} />
              </li>
            ))}
          </ul>
          {editable && <Button size="sm" onClick={() => onChange({ ...doc, hazards: [...doc.hazards, { kind: "mechanical", text: "", cites: [] }] })}>Add hazard</Button>}
        </div>
        <ListField label="PPE" values={doc.ppe} editable={editable} empty="No PPE listed." onChange={(ppe) => onChange({ ...doc, ppe })} />
      </div>
    </Card>
  );
}

export function SopView({ sop, onChange, plantId }: { sop: Sop; onChange: (s: Sop) => void; plantId: string | null }) {
  const [doc, setDoc] = useState<SopDoc>(() => structuredClone(sop.doc));
  const [title, setTitle] = useState(sop.title);
  const [base, setBase] = useState(sop);
  const [tab, setTab] = useState<Tab>("procedure");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [pending, setPending] = useState<StatusAction | null>(null);
  const [reason, setReason] = useState("");
  const [edited, setEdited] = useState(false);
  if (base !== sop) { setBase(sop); setDoc(structuredClone(sop.doc)); setTitle(sop.title); }

  const editable = sop.status === "draft";
  const dirty = !sameDoc(doc, sop.doc) || title.trim() !== sop.title;
  const blocking = sop.check.issues.filter((i) => i.blocking);
  const opl = sop.kind === "opl";
  const change = (d: SopDoc) => { setDoc(d); setEdited(true); };

  async function run(fn: () => Promise<Sop>, done?: string) {
    setBusy(true); setError(null); setNotice(null);
    try { const next = await fn(); onChange(next); setPending(null); setReason(""); if (done) setNotice(done); }
    catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  async function act(a: StatusAction) {
    if (a.needsReason && !pending) { setPending(a); return; }
    if (dirty && editable) { await run(() => saveSop(sop.id, title.trim() || sop.title, doc)); }
    await run(() => setSopStatus(sop.id, a.to, a.needsReason ? reason : undefined), `${STATUS_LABEL[a.to]}.`);
  }
  async function pdf() {
    setError(null);
    try { setNotice(`Saved ${await downloadPdf(sop)}`); } catch (e) { setError((e as Error).message); }
  }

  const stale = !API_CONFIGURED && edited ? OFFLINE_CHECK : dirty ? "Save to rerun the safety check on your edits." : null;
  return (
    <div className="space-y-4">
      <Card>
        <div className="flex flex-wrap items-start justify-between gap-3 px-4 py-3">
          <div className="min-w-0 space-y-1">
            <div className="flex flex-wrap items-center gap-2"><KindBadge kind={sop.kind} /><StatusBadge status={sop.status} />
              <span className="text-xs text-ink-muted">Version {sop.version}{sop.approved_at ? ` · approved ${formatUtc(sop.approved_at)}` : ""}</span></div>
            {editable ? (
              <Input aria-label="Title" className="w-full max-w-2xl text-base font-semibold" value={title} onChange={(e) => setTitle(e.target.value)} />
            ) : <h2 className="text-lg font-semibold text-ink">{sop.title}</h2>}
            <p className="text-sm text-ink-muted">
              {[sop.machine_name, sop.fault_code ? `fault ${sop.fault_code}` : null].filter(Boolean).join(" · ") || "Whole line"}
              {sop.source_incident_id && <> · from <Link className="text-accent-strong hover:underline" href={`/incidents/${encodeURIComponent(sop.source_incident_id)}`}>the incident</Link></>}
              {sop.source_report_id && sop.source_incident_id && <> and <Link className="text-accent-strong hover:underline" href={`/incidents/${encodeURIComponent(sop.source_incident_id)}/report?id=${encodeURIComponent(sop.source_report_id)}`}>its approved report</Link></>}
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            {editable && <Button disabled={!dirty || busy} onClick={() => run(() => saveSop(sop.id, title.trim() || sop.title, doc), "Saved. The safety check ran again.")}>Save</Button>}
            <Needs action="plant_settings.maintenance">{statusActions(sop).map((a) => (
              <Button key={a.to} variant={a.variant} disabled={busy || (a.to !== "draft" && blocking.length > 0 && !dirty)}
                title={a.to !== "draft" && blocking.length > 0 ? "Fix the safety check first" : undefined} onClick={() => act(a)}>{a.label}</Button>
            ))}</Needs>
            <ButtonLink variant="ghost" href={sop.phone_href}>Phone view</ButtonLink>
            <Button variant="ghost" onClick={pdf}>Print (PDF)</Button>
          </div>
        </div>
        {pending && (
          <div className="flex flex-wrap items-end gap-2 border-t border-line px-4 py-3">
            <Field label={pending.to === "draft" && sop.status === "approved" ? "Why reopen? (the approved version stays available)" : "Why send it back?"}>
              <Input value={reason} onChange={(e) => setReason(e.target.value)} className="w-80 max-w-full" />
            </Field>
            <Button variant="primary" disabled={!reason.trim() || busy} onClick={() => act(pending)}>{pending.label}</Button>
            <Button variant="ghost" onClick={() => { setPending(null); setReason(""); }}>Cancel</Button>
          </div>
        )}
        {sop.draft.ai_status !== "skipped" && (
          <div className="border-t border-line px-4 py-2 text-xs text-ink-muted">
            {sop.draft.ai_status === "ok" ? <>{sop.draft.label}{sop.draft.dropped.length > 0 && <> · {sop.draft.dropped.length} AI line{sop.draft.dropped.length === 1 ? "" : "s"} removed by the safety rules
              <details className="mt-1"><summary className="cursor-pointer">Show what was removed and why</summary>
                <ul className="mt-1 list-disc pl-5">{sop.draft.dropped.map((d, i) => <li key={i}>{d.path}: {d.reason}</li>)}</ul></details></>}</>
              : sop.draft.message}
          </div>
        )}
        {(error || notice) && <p role={error ? "alert" : "status"} className={cx("border-t border-line px-4 py-2 text-sm", error ? "text-danger" : "text-success")}>{error ?? notice}</p>}
      </Card>

      <nav aria-label="SOP sections" className="flex gap-1 border-b border-line">
        {(["procedure", "signoffs", "history"] as Tab[]).map((t) => (
          <button key={t} type="button" onClick={() => setTab(t)} aria-current={tab === t ? "page" : undefined}
            className={cx("-mb-px h-10 border-b-2 px-3 text-sm font-medium md:h-9", tab === t ? "border-accent text-ink" : "border-transparent text-ink-muted hover:text-ink")}>
            {t === "procedure" ? (opl ? "Lesson" : "Procedure") : t === "signoffs" ? "Sign-offs" : "History"}
          </button>
        ))}
      </nav>

      {tab === "procedure" && (
        <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_340px]">
          <div className="space-y-4">
            {opl && (
              <Card>
                <CardHeader title="Key point" subtitle="The one thing to remember. One page, one picture." />
                <div className="space-y-2 px-4 py-3">
                  {editable ? <TextArea aria-label="Key point" value={doc.key_point} onChange={(e) => change({ ...doc, key_point: e.target.value })} />
                    : <p className="text-base font-medium text-ink">{doc.key_point || "—"}</p>}
                  <OriginTag origin={itemOrigin(sop, "key_point", doc.key_point, sop.doc.key_point)} />
                  {doc.photo && (
                    <Link href={photoHref(doc.photo.incident_id, doc.photo.event_id)} className="flex items-center gap-2 rounded-md border border-line bg-surface-sunken px-3 py-6 text-sm text-ink-muted hover:text-ink">
                      <span aria-hidden className="text-xl">▣</span> {doc.photo.caption || "Photo from the incident"}
                    </Link>
                  )}
                </div>
              </Card>
            )}
            <HazardsCard sop={sop} doc={doc} base={sop.doc} editable={editable} onChange={change} />
            <Card>
              <CardHeader title="Tools and parts" subtitle="Parts come from what was fitted on the incident; availability is live." />
              <div className="grid gap-4 px-4 py-3 md:grid-cols-2">
                <ListField label="Tools" values={doc.tools} editable={editable} empty="No tools listed." onChange={(tools) => change({ ...doc, tools })} />
                <div>
                  <p className="text-xs font-medium text-ink-muted">Parts</p>
                  {doc.parts.length === 0 ? <p className="mt-1 text-sm text-ink-faint">No parts.</p> : (
                    <ul className="mt-1 space-y-3">
                      {doc.parts.map((p, i) => (
                        <li key={i} className="space-y-1">
                          <p className="text-sm"><PartChip catalog={p.catalog} /> × {p.qty}{p.description && <span className="text-ink-muted"> · {p.description}</span>}</p>
                          <PartAvailability catalogNumber={p.catalog} plantId={plantId} from="troubleshoot" qty={p.qty} />
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
            </Card>
            <Card>
              <CardHeader title="Steps" subtitle="Lock out before any hands-on step. End with a verification step."
                actions={editable ? <div className="flex flex-wrap gap-2">
                  {sop.check.issues.some((i) => i.code === "no_loto" || i.code === "hands_on_before_loto") &&
                    <Button size="sm" variant="primary" onClick={() => change(insertLotoBeforeWork(doc))}>Insert LOTO step before the work</Button>}
                  <Button size="sm" onClick={() => change(addStep(doc, "hands_on"))}>Add step</Button>
                </div> : undefined} />
              <div className="px-4 py-3">
                {doc.steps.length === 0 ? <EmptyState title="No steps yet" body={opl ? "A one-point lesson can be just the key point and a picture." : "Add the steps in the order a technician does them."} />
                  : (
                    <ol className="space-y-3">
                      {doc.steps.map((s, i) => (
                        <StepCard key={s.id} sop={sop} step={s} index={i} base={sop.doc.steps[i]} editable={editable} count={doc.steps.length}
                          onChange={(patch) => change(updateStep(doc, i, patch))} onMove={(by) => change(moveStep(doc, i, by))}
                          onRemove={() => change(removeStep(doc, i))} />
                      ))}
                    </ol>
                  )}
              </div>
            </Card>
            <Card>
              <CardHeader title="Cautions" />
              <div className="px-4 py-3">
                <ListField label="Cautions" values={doc.cautions} editable={editable} empty="None." onChange={(cautions) => change({ ...doc, cautions })} />
              </div>
            </Card>
          </div>
          <div className="space-y-4">
            <CheckPanel check={sop.check} stale={stale} />
            <Card>
              <CardHeader title="Never in a procedure" />
              <ul className="list-disc space-y-1 px-4 py-3 pl-8 text-sm text-ink-muted">
                <li>Bypassing, jumpering or muting a guard, interlock or safety device.</li>
                <li>Writing, downloading or forcing anything in a PLC, robot or drive.</li>
                <li>Saying a part is compatible or safe to install: that is a rule verdict, not an SOP.</li>
              </ul>
            </Card>
          </div>
        </div>
      )}
      {tab === "signoffs" && <Signoffs sop={sop} />}
      {tab === "history" && (
        <Card>
          <CardHeader title="History and versions" subtitle="Every status change is kept; each approved version stays available as a PDF." />
          <ol className="divide-y divide-line">
            {(sop.history ?? []).map((h, i) => (
              <li key={i} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-sm">
                <span><span className="font-mono text-xs text-ink-muted">v{h.version}</span>{" "}
                  {h.from_status ? `${STATUS_LABEL[h.from_status]} → ${STATUS_LABEL[h.to_status]}` : "Created as draft"}
                  {h.reason && <span className="text-ink-muted"> · “{h.reason}”</span>}</span>
                <span className="flex items-center gap-2 text-xs tabular-nums text-ink-muted">{formatUtc(h.changed_at)}
                  {h.to_status === "approved" && <Button size="sm" variant="ghost" onClick={() => downloadPdf(sop, h.version).then((n) => setNotice(`Saved ${n}`), (e) => setError((e as Error).message))}>PDF v{h.version}</Button>}</span>
              </li>
            ))}
          </ol>
        </Card>
      )}
    </div>
  );
}
