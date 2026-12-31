"use client";
/** One handover (brief 180): what stopped, what was fixed, what is still open, what to watch, the outgoing
 *  supervisor's notes, and a one-tap acknowledgement by the incoming supervisor. Print and copy as text.
 *  The full shift report (SQDC, edit, sign) stays one click away under "Full shift report". */
import Link from "next/link";
import { useMemo, useState } from "react";
import { useT } from "@/lib/i18n/use-locale";
import { CarryBlock } from "../carry/carry-block";
import { carrySections } from "../carry/logic";
import type { Carry } from "../carry/types";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Input } from "@/components/ui/primitives";
import { useOnline } from "../offline";
import { makeItem, queueOffline, useOfflineHandler, WaitingPanel } from "../offline/device";
import { ApiError } from "@/lib/api";
import { NotReadNotice } from "../kpis/gap-notice";
import { acknowledgeShiftReport, editShiftReport, getShiftReport } from "./api";
import { buildHandover, handoverText, type Handover } from "./handover";
import { ComposedHandover, HandoverScreen } from "./handover-composed";
import { parseComposed, type DraftLine } from "./handover-draft";
import { HandoverEditor } from "./handover-editor";
import { reportStatusText, windowText } from "./logic";
import { ReportView } from "./report-view";
import type { Fact, ShiftReport } from "./types";
import type { PartsNotRead } from "../parts-read/logic";
import { PartsNotReadNote } from "../parts-read/note";

interface ShiftNumbers { good?: number; scrap?: number; parts_not_read?: PartsNotRead | null }


function FactList({ items, empty }: { items: Fact[]; empty: string }) {
  if (items.length === 0) return <p className="px-4 py-3 text-sm text-ink-muted">{empty}</p>;
  return (
    <ul className="divide-y divide-line">
      {items.map((f) => (
        <li key={f.id} className="px-4 py-2 text-sm">
          {f.href ? <Link href={f.href} className="text-ink hover:underline">{f.text}</Link> : <span className="text-ink">{f.text}</span>}
        </li>
      ))}
    </ul>
  );
}

export function HandoverSections({ report, h }: { report: ShiftReport; h: Handover }) {
  const head = h.stopped.minutes != null ? `${h.stopped.minutes} min unplanned in ${h.stopped.count} stops` : `${h.stopped.count} stops`;
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card className="break-inside-avoid"><CardHeader title="What stopped" subtitle={head} />
        <FactList items={h.stopped.causes} empty="No stops this shift." /></Card>
      <Card className="break-inside-avoid"><CardHeader title="What was fixed and how" />
        <FactList items={h.fixed} empty="No parts were used this shift." /></Card>
      <Card className="break-inside-avoid"><CardHeader title="Still open" />
        <FactList items={h.open} empty="Nothing open." /></Card>
      <Card className="break-inside-avoid"><CardHeader title="What to watch" />
        <FactList items={h.watch} empty="Nothing flagged." /></Card>
      <Card className="break-inside-avoid lg:col-span-2"><CardHeader title="Notes from the outgoing supervisor" />
        <p className="whitespace-pre-wrap px-4 py-3 text-sm text-ink">{report.lead_notes ?? <span className="text-ink-muted">No notes.</span>}</p></Card>
    </div>
  );
}

export function HandoverView({ report, onChange, extraWatch = [] }: { report: ShiftReport; onChange: (r: ShiftReport) => void; extraWatch?: Fact[] }) {
  const h = buildHandover(report, extraWatch);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [copied, setCopied] = useState(false);
  const [tv, setTv] = useState(false);
  const extra = useMemo<DraftLine[]>(() => extraWatch.map((f) => ({ id: `process:${f.id}`, kind: "process", text: f.text, href: f.href, source: "What changed on this line since last week" })), [extraWatch]);
  const sent = parseComposed(report.lead_notes);
  const { t, locale } = useT();
  const [carry, setCarry] = useState<Carry | null>(null);
  const copyText = () => [handoverText(report, h), carry?.text].filter(Boolean).join("\n\n");
  const head = h.stopped.minutes != null ? `${h.stopped.minutes} min unplanned in ${h.stopped.count} stops` : `${h.stopped.count} stops`;

  const online = useOnline();
  // Brief 294: the incoming supervisor's tap with no signal waits on the phone and is sent when signal returns.
  useOfflineHandler("handover_signature", async (item) => {
    const p = item.payload as { op: string; reportId: string; name: string };
    if (p.op !== "acknowledge" || p.reportId !== report.id) return "skip";
    try {
      onChange(await acknowledgeShiftReport(p.reportId, p.name));
    } catch (e) {
      // The server may have got it before the signal dropped: if it is acknowledged under this name, it is done, not a conflict.
      if (e instanceof ApiError && (e.status === 409 || e.status === 412)) {
        const now = await getShiftReport(p.reportId).catch(() => null);
        if (now?.acknowledged_name === p.name) { onChange(now); return; }
      }
      throw e;
    }
  });
  async function acknowledge() {
    const who = name.trim();
    if (!who) return;
    if (!online) {
      try {
        await queueOffline(makeItem({ kind: "handover_signature", target: `handover:${report.id}`, label: `Acknowledge handover ${report.shift_name} (${who})`, payload: { op: "acknowledge", reportId: report.id, name: who } }));
        setName("");
      } catch (e) { setError(e); }
      return;
    }
    setBusy(true);
    setError(null);
    try {
      onChange(await acknowledgeShiftReport(report.id, who));
    } catch (e) { setError(e); } finally { setBusy(false); }
  }
  async function copy() {
    try { await navigator.clipboard.writeText(copyText()); setCopied(true); setTimeout(() => setCopied(false), 2000); }
    catch { /* the text is shown under "Copy as text" */ }
  }

  const tone = report.status === "draft" ? "neutral" : report.status === "signed" ? "info" : "success";
  return (
    <div className="space-y-4">
      <Card className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-base font-semibold text-ink">Shift {report.shift_name} · {report.shift_day}</h2>
            <Badge tone={tone}>{reportStatusText(report.status)}</Badge>
          </div>
          <p className="mt-0.5 text-xs text-ink-muted">
            {windowText(report.start_at, report.end_at)}
            {report.signed_name && <> · handed over by {report.signed_name}</>}
          </p>
        </div>
        <div className="flex flex-wrap gap-2 print:hidden">
          <Button onClick={copy} aria-live="polite">{copied ? "Copied" : "Copy as text"}</Button>
          {report.status !== "draft" && <Button onClick={() => setTv(true)}>Show on the line screen</Button>}
          <Button onClick={() => window.print()}>Print</Button>
        </div>
      </Card>
      {error != null && <ErrorNotice error={error} />}
      <NotReadNotice value={report.not_read} />
      <PartsNotReadNote value={(report.numbers as ShiftNumbers).parts_not_read} counted={(report.numbers as ShiftNumbers).good ?? 0}
        rejects={(report.numbers as ShiftNumbers).scrap ?? 0} />
      <CarryBlock kind="report" id={report.id} signed={report.status !== "draft"} version={report.safety.events} onView={setCarry}
        onSafetyNone={async () => onChange(await editShiftReport(report.id, { safety_events: 0 }))} />

      {report.status === "acknowledged" && (
        <p role="status" className="rounded-md border border-line bg-surface-sunken px-3 py-2 text-sm text-ink">
          Acknowledged by {report.acknowledged_name}{report.acknowledged_at && <> on {report.acknowledged_at.slice(0, 16).replace("T", " ")} UTC</>}.
        </p>
      )}
      <WaitingPanel kinds={["handover_signature"]} />
      {report.status === "signed" && (
        <Card className="print:hidden">
          <CardHeader title="Incoming supervisor" subtitle={report.can_acknowledge
            ? "One tap says you have read this and take over the open items."
            : "Someone other than the person who handed over acknowledges it."} />
          <div className="flex flex-wrap items-end gap-2 px-4 py-3">
            <label className="text-sm text-ink">Your name
              <Input className="mt-1" value={name} onChange={(e) => setName(e.target.value)} maxLength={120}
                placeholder="e.g. Raj" disabled={!report.can_acknowledge} />
            </label>
            <Button variant="primary" disabled={busy || !report.can_acknowledge || !name.trim()} onClick={acknowledge}>
              {busy ? "Saving…" : "Acknowledge handover"}
            </Button>
          </div>
        </Card>
      )}

      {report.status === "draft" ? <HandoverEditor report={report} onChange={onChange} head={head} extra={extra} /> : (
        <Card aria-label="Handover">
          <CardHeader title="Handed over" subtitle="What the outgoing engineer kept, pinned items first" />
          <div className="px-4 py-3"><ComposedHandover sections={sent} /></div>
        </Card>
      )}
      {tv && <HandoverScreen title={`${report.line.name} · shift ${report.shift_name} handover`}
        subtitle={`${report.shift_day}${report.signed_name ? ` · from ${report.signed_name}` : ""}${report.acknowledged_name ? ` · taken over by ${report.acknowledged_name}` : ""}`}
        sections={[...(carry ? carrySections(carry, t, locale) : []), ...sent]} onClose={() => setTv(false)} />}

      <details className="print:hidden">
        <summary className="cursor-pointer text-sm text-ink-muted">Shift facts by section</summary>
        <div className="mt-3"><HandoverSections report={report} h={h} /></div>
      </details>
      <details className="print:hidden">
        <summary className="cursor-pointer text-sm text-ink-muted">Copy as text</summary>
        <textarea readOnly value={copyText()} rows={14} aria-label="Handover as text" onFocus={(e) => e.currentTarget.select()}
          className="mt-2 w-full rounded-md border border-line-strong bg-surface px-3 py-2 font-mono text-xs text-ink" />
      </details>
      <details className="print:hidden">
        <summary className="cursor-pointer text-sm text-ink-muted">Full shift report: SQDC, edit and sign</summary>
        <div className="mt-3"><ReportView report={report} onChange={onChange} hideAck /></div>
      </details>
    </div>
  );
}
