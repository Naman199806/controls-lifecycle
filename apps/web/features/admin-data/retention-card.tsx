"use client";
/** How long data is kept, per company: readings, photos and the audit log (briefs 293, 303). */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, Field, Input, Skeleton } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { Notice } from "@/features/tenants/settings-ui";
import { getReadingRetention, getRecordRetention, putReadingRetention, putRecordRetention } from "./api";
import { recordRetentionErrors, retentionErrors } from "./logic";
import { Needs } from "@/features/write-access/needs";

function ReadingsCard() {
  const { data, error, reload } = useLoad(getReadingRetention, []);
  const [raw, setRaw] = useState<string | null>(null);
  const [minute, setMinute] = useState<string | null>(null);
  const [hour, setHour] = useState<string | null>(null);        // "" means kept for good
  const [busy, setBusy] = useState(false);
  const [saveError, setSaveError] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);
  if (error) return <ErrorNotice error={error} />;
  if (!data) return <Skeleton className="h-40 w-full" />;
  const r = Number(raw ?? data.raw_days), m = Number(minute ?? data.minute_days);
  const hv = hour ?? (data.hour_days === null ? "" : String(data.hour_days));
  const h = hv === "" ? null : Number(hv);
  const problems = retentionErrors(r, m, h);

  async function save() {
    setBusy(true); setSaveError(null); setSaved(false);
    try { await putReadingRetention({ raw_days: r, minute_days: m, hour_days: h }); setSaved(true); setRaw(null); setMinute(null); setHour(null); reload(); }
    catch (e) { setSaveError(e); } finally { setBusy(false); }
  }

  return (
    <Card>
      <CardHeader title="How long readings are kept" subtitle="Live tag values are kept in full for a short time, then as per-minute and per-hour figures. Imported history files are not removed by this schedule." />
      <div className="space-y-3 px-4 py-3">
        <ul className="space-y-1 text-sm" aria-label="Current retention">
          {data.lines.map((l) => <li key={l.data}><span className="font-medium text-ink">{l.data}:</span> {l.kept}<span className="text-ink-muted"> — {l.detail}</span></li>)}
        </ul>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <Field label="Raw readings (days)" hint="1 to 60. Not yet for values from live connections, which are kept"><Input type="number" min={1} max={60} value={raw ?? data.raw_days} onChange={(e) => setRaw(e.target.value)} /></Field>
          <Field label="Per-minute values (days)" hint="30 to 800"><Input type="number" min={30} max={800} value={minute ?? data.minute_days} onChange={(e) => setMinute(e.target.value)} /></Field>
          <Field label="Per-hour values (days)" hint="Empty: kept"><Input type="number" min={395} max={3650} value={hv} onChange={(e) => setHour(e.target.value)} /></Field>
        </div>
        {problems.map((p) => <p key={p} role="alert" className="text-xs text-danger">{p}</p>)}
        <Button onClick={save} disabled={busy || problems.length > 0}>{busy ? "Saving…" : "Save retention"}</Button>
        {saved && <Notice tone="success">Saved. Older readings are removed by the nightly clean-up.</Notice>}
        {saveError != null && <ErrorNotice error={saveError} />}
      </div>
    </Card>
  );
}

// ---- photos and audit log (brief 303) ----------------------------------------------------------------

function RecordsCard() {
  const { data, error, reload } = useLoad(getRecordRetention, []);
  const [audit, setAudit] = useState<string | null>(null);
  const [photo, setPhoto] = useState<string | null>(null);      // "" means kept
  const [busy, setBusy] = useState(false);
  const [saveError, setSaveError] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);
  if (error) return <ErrorNotice error={error} />;
  if (!data) return <Skeleton className="h-40 w-full" />;
  const a = Number(audit ?? data.audit_days);
  const pv = photo ?? (data.photo_days === null ? "" : String(data.photo_days));
  const p = pv === "" ? null : Number(pv);
  const problems = recordRetentionErrors(a, p);

  async function save() {
    setBusy(true); setSaveError(null); setSaved(false);
    try { await putRecordRetention({ audit_days: a, photo_days: p }); setSaved(true); setAudit(null); setPhoto(null); reload(); }
    catch (e) { setSaveError(e); } finally { setBusy(false); }
  }

  return (
    <Card>
      <CardHeader title="How long photos and the audit log are kept" subtitle="Older ones are removed by the nightly clean-up. A removed photo cannot be brought back." />
      <div className="space-y-3 px-4 py-3">
        <ul className="space-y-1 text-sm" aria-label="Current photo and audit retention">
          {data.lines.map((l) => <li key={l.data}><span className="font-medium text-ink">{l.data}:</span> {l.kept}<span className="text-ink-muted"> — {l.detail}</span></li>)}
        </ul>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="Photos (days)" hint="Empty: kept"><Input type="number" min={30} max={3650} value={pv} onChange={(e) => setPhoto(e.target.value)} /></Field>
          <Field label="Audit log (days)" hint="365 or more"><Input type="number" min={365} max={36500} value={audit ?? data.audit_days} onChange={(e) => setAudit(e.target.value)} /></Field>
        </div>
        {problems.map((x) => <p key={x} role="alert" className="text-xs text-danger">{x}</p>)}
        <Button onClick={save} disabled={busy || problems.length > 0}>{busy ? "Saving…" : "Save photo and audit retention"}</Button>
        {saved && <Notice tone="success">Saved.</Notice>}
        {saveError != null && <ErrorNotice error={saveError} />}
      </div>
    </Card>
  );
}

export function RetentionCard() {
  return (
    <>
      <Needs action="company.settings" block><ReadingsCard /></Needs>
      <Needs action="company.settings" block><RecordsCard /></Needs>
    </>
  );
}
