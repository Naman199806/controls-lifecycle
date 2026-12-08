"use client";
/** Retention settings and the full company export (brief 101). */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, Field, Input } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import { exportTenant, getSettings, putSettings } from "./api";
import { fmtTime } from "./logic";

const years = (d: number) => (d / 365).toFixed(d % 365 === 0 ? 0 : 1);

export function RetentionCard() {
  const { data, error, reload } = useLoad(getSettings, []);
  const [audit, setAudit] = useState<string>("");
  const [loto, setLoto] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [saveError, setSaveError] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);
  const a = audit || String(data?.audit_retention_days ?? "");
  const l = loto || String(data?.loto_retention_days ?? "");
  const bad = [a, l].some((v) => !/^\d+$/.test(v) || Number(v) < 365 || Number(v) > 36500);

  async function save() {
    setBusy(true); setSaveError(null); setSaved(false);
    try { await putSettings({ audit_retention_days: Number(a), loto_retention_days: Number(l) }); setSaved(true); setAudit(""); setLoto(""); reload(); }
    catch (e) { setSaveError(e); } finally { setBusy(false); }
  }

  return (
    <Card>
      <CardHeader title="Retention" subtitle="How long records are kept before the nightly purge removes them. Never less than one year." />
      <div className="space-y-3 px-4 py-3">
        {error != null ? <ErrorNotice error={error} /> : !data ? <ListSkeleton rows={2} label="Loading retention" /> : (
          <>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <Field label="Audit trail (days)" hint={`${years(Number(a) || 0)} years. IATF 16949 7.5.3.2.1: life of the part plus one year, unless your customer says otherwise.`}>
                <Input inputMode="numeric" value={a} onChange={(e) => setAudit(e.target.value)} aria-invalid={bad} />
              </Field>
              <Field label="LOTO records (days)" hint={`${years(Number(l) || 0)} years. Members can never delete a LOTO record.`}>
                <Input inputMode="numeric" value={l} onChange={(e) => setLoto(e.target.value)} aria-invalid={bad} />
              </Field>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <Button variant="primary" onClick={save} disabled={busy || bad}>{busy ? "Saving…" : "Save retention"}</Button>
              {bad && <span role="alert" className="text-xs text-danger">Use 365 to 36500 days.</span>}
              {data.updated_at && <span className="text-xs text-ink-faint">Last changed {fmtTime(data.updated_at)}</span>}
            </div>
            {saved && <Notice tone="success">Saved. The change is in the audit trail.</Notice>}
            {saveError != null && <ErrorNotice error={saveError} />}
          </>
        )}
      </div>
    </Card>
  );
}

export function ExportCard() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [done, setDone] = useState<string | null>(null);
  return (
    <Card>
      <CardHeader title="Export all company data"
        subtitle="One JSON file per table plus your stored files, as a zip. Key and token hashes are never included. The export is recorded in the audit trail." />
      <div className="space-y-3 px-4 py-3">
        <div className="flex flex-wrap items-center gap-3">
          <Button onClick={async () => {
            setBusy(true); setError(null); setDone(null);
            try { setDone(await exportTenant()); } catch (e) { setError(e); } finally { setBusy(false); }
          }} disabled={busy}>{busy ? "Preparing export…" : "Export all data"}</Button>
        </div>
        <p className="text-xs text-ink-muted">
          Leaving or asked to delete everything? The company owner asks in writing; we offer this export first, then
          delete the company. Deletion removes every record, the audit trail included (docs/compliance/retention.md).
        </p>
        {done && <Notice tone="success">Downloaded {done}.</Notice>}
        {error != null && <ErrorNotice error={error} />}
      </div>
    </Card>
  );
}
