"use client";
/** PFMEA of the line (AIAG-VDA): rows proposed from incidents and approved 8D root causes, occurrence from the
 *  failure rate, detection from controls. Engineers edit and approve; S / O / D, RPN and action priority are
 *  scored by rules.pfmea on the API. Export to XLSX in the standard layout. */
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, EmptyState, Field, Input, Select } from "@/components/ui/primitives";
import { exportPfmeaXlsx, proposePfmea, savePfmea, setPfmeaStatus } from "./api";
import { AP_LABEL, AP_TONE, parseRating, sortPfmea } from "./logic";
import type { Control, ControlKind, PfmeaItem, PfmeaRow, RowAction } from "./types";

const DETECTION_KINDS: { key: ControlKind; label: string }[] = [
  { key: "error_proofing", label: "Error-proofing" }, { key: "automatic_stop", label: "Sensor stops the machine" },
  { key: "automatic_alarm", label: "Sensor alarm" }, { key: "gauge_check", label: "Gauge check" },
  { key: "visual_inspection", label: "Visual inspection" }, { key: "audit", label: "Audit" }, { key: "none", label: "None" },
];

function Rating({ label, value }: { label: string; value: number | null }) {
  return (
    <div className="text-center">
      <div className="text-[11px] font-medium uppercase tracking-wide text-ink-muted">{label}</div>
      <div className="text-base font-semibold tabular-nums text-ink">{value ?? "—"}</div>
    </div>
  );
}

function Editor({ item, onSaved, onCancel }: { item: PfmeaItem; onSaved: (i: PfmeaItem) => void; onCancel: () => void }) {
  const [row, setRow] = useState<PfmeaRow>(item.row);
  const [sod, setSod] = useState({ s: String(item.row.severity ?? ""), o: String(item.row.occurrence ?? ""), d: String(item.row.detection ?? "") });
  const [det, setDet] = useState<Control>(item.row.detection_controls[0] ?? { kind: "none", text: "" });
  const [act, setAct] = useState<RowAction>(item.row.actions[0] ?? { text: "", owner: "", due_on: null, status: "open" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const ratings = { s: parseRating(sod.s), o: parseRating(sod.o), d: parseRating(sod.d) };
  const bad = Object.values(ratings).includes("invalid");
  const save = async () => {
    if (bad) return;
    setBusy(true); setError(null);
    const next: PfmeaRow = {
      ...row, severity: ratings.s as number | null, occurrence: ratings.o as number | null, detection: ratings.d as number | null,
      detection_controls: det.text.trim() ? [det, ...item.row.detection_controls.slice(1)] : item.row.detection_controls.slice(1),
      actions: act.text.trim() ? [act, ...item.row.actions.slice(1)] : item.row.actions.slice(1),
    };
    try { onSaved(await savePfmea(item.id, next)); } catch (e) { setError(e); } finally { setBusy(false); }
  };
  const text = (k: keyof PfmeaRow, label: string) => (
    <Field label={label}>
      <Input className="h-10 md:h-9" value={String(row[k] ?? "")} onChange={(e) => setRow({ ...row, [k]: e.target.value })} />
    </Field>
  );
  return (
    <div className="mt-3 space-y-3 rounded-md border border-line bg-surface-sunken p-3">
      <div className="grid gap-3 md:grid-cols-2">
        {text("process_step", "Process step")}
        {text("function", "Function")}
        {text("failure_mode", "Failure mode")}
        {text("effect", "Effect")}
        {text("cause", "Cause")}
        {text("justification", "Justification (only when a High row needs no action)")}
      </div>
      <div className="grid grid-cols-3 gap-3 md:w-80">
        {(["s", "o", "d"] as const).map((k) => (
          <Field key={k} label={{ s: "Severity", o: "Occurrence", d: "Detection" }[k]}>
            <Input inputMode="numeric" className="h-10 md:h-9" aria-invalid={ratings[k] === "invalid"} value={sod[k]}
              onChange={(e) => setSod({ ...sod, [k]: e.target.value })} placeholder="1-10" />
          </Field>
        ))}
      </div>
      {bad && <p className="text-xs text-danger">Ratings are whole numbers from 1 to 10.</p>}
      <div className="grid gap-3 md:grid-cols-[14rem_1fr]">
        <Field label="Detection control type">
          <Select className="h-10 md:h-9" value={det.kind} onChange={(e) => setDet({ ...det, kind: e.target.value as ControlKind })}>
            {DETECTION_KINDS.map((k) => <option key={k.key} value={k.key}>{k.label}</option>)}
          </Select>
        </Field>
        <Field label="Detection control"><Input className="h-10 md:h-9" value={det.text} onChange={(e) => setDet({ ...det, text: e.target.value })} /></Field>
      </div>
      <div className="grid gap-3 md:grid-cols-[1fr_12rem_10rem]">
        <Field label="Recommended action"><Input className="h-10 md:h-9" value={act.text} onChange={(e) => setAct({ ...act, text: e.target.value })} /></Field>
        <Field label="Owner"><Input className="h-10 md:h-9" value={act.owner} onChange={(e) => setAct({ ...act, owner: e.target.value })} /></Field>
        <Field label="Due"><Input type="date" className="h-10 md:h-9" value={act.due_on ?? ""} onChange={(e) => setAct({ ...act, due_on: e.target.value || null })} /></Field>
      </div>
      {error != null && <ErrorNotice error={error} />}
      <div className="flex gap-2">
        <Button size="sm" variant="primary" disabled={busy || bad} onClick={save}>Save row</Button>
        <Button size="sm" variant="ghost" onClick={onCancel}>Cancel</Button>
      </div>
    </div>
  );
}

function RowCard({ item, onChange }: { item: PfmeaItem; onChange: (i: PfmeaItem) => void }) {
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const r = item.row;
  const ap = item.score.action_priority;
  const approve = async () => {
    setBusy(true); setError(null);
    try { onChange(await setPfmeaStatus(item.id, "approved")); } catch (e) { setError(e); } finally { setBusy(false); }
  };
  return (
    <li id={item.id} className="rounded-lg border border-line bg-surface px-4 py-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            {ap ? <Badge tone={AP_TONE[ap]}>AP {AP_LABEL[ap]}</Badge> : <Badge>Not scored</Badge>}
            <Badge tone={item.status === "approved" ? "success" : item.status === "proposed" ? "info" : "neutral"}>
              {item.status === "approved" ? `Approved v${item.version}` : item.status === "proposed" ? "Proposed from data" : `Draft v${item.version}`}
            </Badge>
            <span className="text-xs text-ink-muted">{item.machine_name ?? r.process_step}{item.fault_code && <> · <span className="font-mono">{item.fault_code}</span></>}</span>
          </div>
          <h3 className="mt-1 text-sm font-semibold text-ink">{r.failure_mode || "Failure mode not set"}</h3>
          <dl className="mt-1 grid gap-x-4 gap-y-0.5 text-sm md:grid-cols-2">
            <div><dt className="inline text-ink-muted">Effect: </dt><dd className="inline">{r.effect || <span className="text-ink-faint">not set</span>}</dd></div>
            <div><dt className="inline text-ink-muted">Cause: </dt><dd className="inline">{r.cause || <span className="text-ink-faint">not known yet (no approved 8D)</span>}</dd></div>
            <div><dt className="inline text-ink-muted">Prevention: </dt><dd className="inline">{r.prevention_controls.map((c) => c.text).join("; ") || "—"}</dd></div>
            <div><dt className="inline text-ink-muted">Detection: </dt><dd className="inline">{r.detection_controls.map((c) => c.text).join("; ") || "—"}</dd></div>
            {r.actions.length > 0 && <div className="md:col-span-2"><dt className="inline text-ink-muted">Action: </dt>
              <dd className="inline">{r.actions.map((a) => `${a.text}${a.owner ? ` (${a.owner}${a.due_on ? `, ${a.due_on}` : ""})` : ""}`).join("; ")}</dd></div>}
          </dl>
        </div>
        <div className="flex items-center gap-3 rounded-md border border-line px-3 py-1.5">
          <Rating label="S" value={r.severity} /><Rating label="O" value={r.occurrence} /><Rating label="D" value={r.detection} />
          <div className="border-l border-line pl-3"><Rating label="RPN" value={item.score.rpn} /></div>
        </div>
      </div>
      {(item.basis || item.data_note) && (
        <div className="mt-2 rounded-md bg-surface-sunken px-3 py-2 text-xs text-ink-muted">
          {item.data_note && <p className="font-medium text-ink">{item.data_note}</p>}
          {item.basis && <p>Occurrence from data: {item.basis.occurrence.message}</p>}
          {item.basis && <p>{item.basis.severity_note}</p>}
          <p className="mt-1">
            {item.incident_hrefs.length > 0 && <>From {item.incident_hrefs.length} incident{item.incident_hrefs.length > 1 ? "s" : ""}
              {" "}(<Link className="underline" href={item.incident_hrefs[0]}>latest</Link>)</>}
            {item.problem_report_href && <> · cause from an <Link className="underline" href={item.problem_report_href}>approved 8D</Link></>}
          </p>
        </div>
      )}
      {!item.check.ok && item.status !== "approved" && (
        <ul className="mt-2 list-disc pl-5 text-xs text-ink-muted">
          {item.check.issues.slice(0, 5).map((i, n) => <li key={n}>{i.message}</li>)}
        </ul>
      )}
      {editing ? <Editor item={item} onSaved={(i) => { onChange(i); setEditing(false); }} onCancel={() => setEditing(false)} /> : (
        <div className="mt-3 flex flex-wrap gap-2">
          <Button size="sm" onClick={() => setEditing(true)}>{item.status === "approved" ? "Revise" : "Edit"}</Button>
          {item.status === "draft" && <Button size="sm" variant="primary" disabled={busy || !item.check.ok} onClick={approve}
            title={item.check.ok ? undefined : "Complete the row first"}>Approve</Button>}
        </div>
      )}
      {error != null && <ErrorNotice className="mt-2" error={error} />}
    </li>
  );
}

export function PfmeaPanel({ lineId, items, source, onChange, onProposed }: {
  lineId: string; items: PfmeaItem[]; source: string; onChange: (i: PfmeaItem) => void; onProposed: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const act = async (fn: () => Promise<string>) => {
    setBusy(true); setError(null); setMsg(null);
    try { setMsg(await fn()); } catch (e) { setError(e); } finally { setBusy(false); }
  };
  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-4 py-3">
        <div className="min-w-0">
          <h2 className="text-sm font-semibold text-ink">Process FMEA · {items.length} rows</h2>
          <p className="text-xs text-ink-muted">Rows proposed from incidents and approved 8D reports; an engineer edits and approves. Action priority per AIAG-VDA.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" disabled={busy} onClick={() => act(async () => {
            const r = await proposePfmea(lineId, 365); onProposed();
            return `${r.created} rows proposed, ${r.refreshed} updated with the latest failure data.`;
          })}>Propose from incidents</Button>
          <Button size="sm" variant="primary" disabled={busy || items.length === 0}
            onClick={() => act(async () => `Saved ${await exportPfmeaXlsx(lineId)}.`)}>Export XLSX</Button>
        </div>
      </div>
      <div className="px-4 py-3">
        {msg && <p className="mb-3 text-sm text-ink-muted" role="status">{msg}</p>}
        {error != null && <ErrorNotice className="mb-3" error={error} />}
        {items.length === 0 ? (
          <EmptyState title="No PFMEA rows yet" body="Propose rows from this line's incidents: failure modes, causes from approved 8D reports and occurrence from the failure rate." />
        ) : <ul className="space-y-3">{sortPfmea(items).map((i) => <RowCard key={i.id} item={i} onChange={onChange} />)}</ul>}
        <p className="mt-3 text-xs text-ink-faint">Rule source: {source}</p>
      </div>
    </Card>
  );
}
