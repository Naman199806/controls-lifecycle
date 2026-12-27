"use client";
/** One shift report: SQDC tiles, the cited narrative, the facts by section, the outgoing lead's edits and
 *  sign-off, the incoming lead's acknowledgement, print and copy. Numbers come from fixed rules; the AI only wrote
 *  the narrative lines, each citing facts. */
import Link from "next/link";
import { useState } from "react";
import { Explain } from "@/components/ui/explain";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Field, Input, cx } from "@/components/ui/primitives";
import { acknowledgeShiftReport, editShiftReport, rebuildShiftReport, signShiftReport } from "./api";
import { citeText, reportStatusText, windowText } from "./logic";
import { DowntimeSource } from "@/components/metric/downtime-source";
import { SqdcTiles } from "./sqdc-tiles";
import type { ShiftReport } from "./types";

const TEXTAREA = "w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-accent";

export function ReportView({ report, onChange, hideAck = false }: { report: ShiftReport; onChange: (r: ShiftReport) => void; hideAck?: boolean }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [copied, setCopied] = useState(false);

  async function run(label: string, fn: () => Promise<ShiftReport>) {
    setBusy(label);
    setError(null);
    try { onChange(await fn()); } catch (e) { setError(e); } finally { setBusy(null); }
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(report.summary_text);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch { /* clipboard unavailable: the text is selectable below */ }
  }

  const statusTone = report.status === "draft" ? "neutral" : report.status === "signed" ? "info" : "success";
  return (
    <div className="space-y-4">
      <Card className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-base font-semibold text-ink">Shift {report.shift_name} · {report.shift_day}</h2>
            <Badge tone={statusTone}>{reportStatusText(report.status)}</Badge>
          </div>
          <p className="mt-0.5 text-xs text-ink-muted">
            {windowText(report.start_at, report.end_at)} · built {new Date(report.built_at).toUTCString().slice(17, 22)} UTC
            {report.signed_name && <> · signed by {report.signed_name}</>}
            {report.acknowledged_name && <> · acknowledged by {report.acknowledged_name}</>}
          </p>
        </div>
        <div className="flex flex-wrap gap-2 print:hidden">
          <Button onClick={copy} aria-live="polite">{copied ? "Copied" : "Copy summary text"}</Button>
          <Button onClick={() => window.print()}>Print or save as PDF</Button>
          {report.can_edit && (
            <Button disabled={busy !== null} onClick={() => run("rebuild", () => rebuildShiftReport(report.id))}>
              {busy === "rebuild" ? "Rebuilding…" : "Rebuild from latest data"}
            </Button>
          )}
        </div>
      </Card>

      {error != null && <ErrorNotice error={error} />}

      <SqdcTiles tiles={report.tiles} />
      <DowntimeSource down={report.downtime} lineId={report.line.id} />

      <Card>
        <CardHeader title="Shift summary" subtitle={
          report.narrative.origin === "ai" ? <Badge tone="info">{report.narrative.label}</Badge>
            : report.narrative.origin === "person" ? report.narrative.label : "No summary yet"} />
        <div className="px-4 py-3">
          {report.narrative.lines.length === 0 ? (
            <p className="text-sm text-ink-muted">{report.narrative.message ?? "The facts below stand on their own; write a summary if you want one."}</p>
          ) : (
            <ol className="space-y-1.5 text-sm text-ink">
              {report.narrative.lines.map((l, i) => (
                <li key={i} className="flex gap-2">
                  <span className="text-ink-faint">{i + 1}.</span>
                  <span>
                    {l.text}{" "}
                    {l.cite_labels.length > 0 && (
                      <span className="whitespace-nowrap text-xs text-ink-muted">
                        [{l.cite_labels.map((c, j) => (
                          <span key={c}>{j > 0 && ", "}<a href={`#fact-${c}`} className="underline decoration-dotted hover:text-ink">{c}</a></span>
                        ))}]
                      </span>
                    )}
                  </span>
                </li>
              ))}
            </ol>
          )}
          {report.narrative.dropped.length > 0 && (
            <details className="mt-2 text-xs text-ink-muted print:hidden">
              <summary className="cursor-pointer">{report.narrative.dropped.length} AI line{report.narrative.dropped.length === 1 ? "" : "s"} removed by the checks</summary>
              <ul className="mt-1 list-disc pl-5">{report.narrative.dropped.map((d) => <li key={d}>{d}</li>)}</ul>
            </details>
          )}
        </div>
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        {report.sections.map((s) => (
          <Card key={s.key} className="break-inside-avoid">
            <CardHeader title={s.title} />
            {s.facts.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">Nothing this shift.</p> : (
              <ul className="divide-y divide-line">
                {s.facts.map((f) => (
                  <li key={f.id} id={`fact-${f.label}`} className="flex gap-3 px-4 py-2 text-sm target:bg-accent-soft">
                    <span className="w-8 shrink-0 font-mono text-xs leading-5 text-ink-faint">{f.label}</span>
                    {f.href ? <Link href={f.href} className="text-ink hover:underline">{f.text}</Link> : <span className="text-ink">{f.text}</span>}
                  </li>
                ))}
              </ul>
            )}
          </Card>
        ))}
      </div>

      {report.lead_notes && !report.can_edit && (
        <Card className="px-4 py-3 text-sm"><span className="font-medium">Lead notes:</span> {report.lead_notes}</Card>
      )}

      {report.can_edit && <EditPanel report={report} busy={busy} run={run} />}
      {!hideAck && report.status === "signed" && <AckPanel report={report} busy={busy} run={run} />}

      {report.edits.length > 0 && (
        <details className="text-xs text-ink-muted print:hidden">
          <summary className="cursor-pointer">Edit history ({report.edits.length})</summary>
          <ul className="mt-1 space-y-0.5 pl-4">
            {report.edits.map((e, i) => <li key={i}>{e.at.slice(0, 16).replace("T", " ")} · {e.by_name ?? "someone"} changed {e.field.replace("_", " ")}</li>)}
          </ul>
        </details>
      )}

      <details className="print:hidden">
        <summary className="cursor-pointer text-sm text-ink-muted">Email-ready text</summary>
        <textarea readOnly value={report.summary_text} rows={12} aria-label="Email-ready summary text"
          className={cx(TEXTAREA, "mt-2 font-mono text-xs")} onFocus={(e) => e.currentTarget.select()} />
        <p className="mt-1 text-xs text-ink-faint">Copy it into your email. Nothing is sent from here.</p>
      </details>
    </div>
  );
}

type Run = (label: string, fn: () => Promise<ShiftReport>) => Promise<void>;

function EditPanel({ report, busy, run }: { report: ShiftReport; busy: string | null; run: Run }) {
  const [name, setName] = useState("");
  const [notes, setNotes] = useState(report.lead_notes ?? "");
  const [events, setEvents] = useState(report.safety.events == null ? "" : String(report.safety.events));
  const [safetyNotes, setSafetyNotes] = useState(report.safety.notes ?? "");
  const [narrative, setNarrative] = useState<string | null>(null);
  const evNum = events.trim() === "" ? null : Number(events);
  const evOk = evNum === null || (Number.isInteger(evNum) && evNum >= 0 && evNum <= 999);

  function save() {
    const body: Parameters<typeof editShiftReport>[1] = { by_name: name || null };
    if (notes !== (report.lead_notes ?? "")) body.lead_notes = notes || null;
    if (evNum !== report.safety.events) body.safety_events = evNum;
    if (safetyNotes !== (report.safety.notes ?? "")) body.safety_notes = safetyNotes || null;
    if (narrative !== null) body.narrative_text = narrative;
    return run("save", () => editShiftReport(report.id, body));
  }

  return (
    <Card className="print:hidden">
      <CardHeader title="Outgoing lead: check, edit and sign" subtitle="Every change is kept with your name. Signing freezes the report." />
      <div className="grid gap-4 px-4 py-3 md:grid-cols-2">
        <Field label="Your name">
          <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Ana" maxLength={120} />
        </Field>
        <Field label="Safety events this shift" hint={<>Injuries, first aid and <Explain term="near_miss">near miss</Explain>es. 0 if none: needed to sign.</>}>
          <Input type="number" min={0} max={999} inputMode="numeric" value={events} onChange={(e) => setEvents(e.target.value)}
            aria-invalid={!evOk} />
        </Field>
        <Field label="Safety notes (optional)">
          <Input value={safetyNotes} onChange={(e) => setSafetyNotes(e.target.value)} maxLength={1000} />
        </Field>
        <Field label="Lead notes for the next shift">
          <textarea className={TEXTAREA} rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={4000} />
        </Field>
        <div className="md:col-span-2">
          {narrative === null ? (
            <Button variant="ghost" size="sm" onClick={() => setNarrative(report.narrative.lines.map((l) => l.text).join("\n"))}>
              Rewrite the summary in my words
            </Button>
          ) : (
            <Field label="Summary (one line per point)" hint="Your text replaces the AI suggestion; the facts stay as built.">
              <textarea className={TEXTAREA} rows={5} value={narrative} onChange={(e) => setNarrative(e.target.value)} maxLength={4000} />
            </Field>
          )}
        </div>
      </div>
      <div className="flex flex-wrap items-center justify-end gap-2 border-t border-line px-4 py-3">
        {!report.can_sign && <span className="mr-auto text-xs text-ink-muted">Save the safety count to sign.</span>}
        <Button disabled={busy !== null || !evOk} onClick={save}>{busy === "save" ? "Saving…" : "Save changes"}</Button>
        <Button variant="primary" disabled={busy !== null || !report.can_sign || !name.trim()}
          onClick={() => run("sign", () => signShiftReport(report.id, name.trim()))}>
          {busy === "sign" ? "Signing…" : "Sign the report"}
        </Button>
      </div>
    </Card>
  );
}

function AckPanel({ report, busy, run }: { report: ShiftReport; busy: string | null; run: Run }) {
  const [name, setName] = useState("");
  return (
    <Card className="print:hidden">
      <CardHeader title="Incoming lead: acknowledge the handover"
        subtitle={report.can_acknowledge ? "You have read the report and take over the open items."
          : "Someone other than the person who signed acknowledges it."} />
      <div className="flex flex-wrap items-end gap-2 px-4 py-3">
        <Field label="Your name">
          <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Raj" maxLength={120} disabled={!report.can_acknowledge} />
        </Field>
        <Button variant="primary" disabled={busy !== null || !report.can_acknowledge || !name.trim()}
          onClick={() => run("ack", () => acknowledgeShiftReport(report.id, name.trim()))}>
          {busy === "ack" ? "Saving…" : "Acknowledge"}
        </Button>
      </div>
    </Card>
  );
}

export { citeText };
