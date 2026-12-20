"use client";
/** Settings > Security (brief 111): single sign-on, full export, audit trail by date range, company deletion. */
import { useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Field, Input, Select, Skeleton } from "@/components/ui/primitives";
import { fmtTime } from "@/features/compliance/logic";
import { useLoad } from "@/features/plants/use-load";
import { ConfirmDialog, ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import {
  apiBase, canDownload, cancelDeletion, deleteSso, downloadAuditRange, getRetention, getSso, listDeletions, listExports, putRetention, putSso,
  requestDeletion, requestExport,
} from "./api";
import {
  absoluteLink, domainError, enforceBlocker, exportState, fmtBytes, holdLeft, isoDay, normalizeDomain, pendingDeletion,
  rangeError, retentionErrors,
} from "./logic";
import type { ProviderId } from "./types";

// ---- single sign-on ----------------------------------------------------------------------------------

export function SsoCard() {
  const { data, error, reload } = useLoad(getSso, []);
  const [provider, setProvider] = useState<ProviderId | "">("");
  const [domain, setDomain] = useState("");
  const [enforced, setEnforced] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [saveError, setSaveError] = useState<unknown>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [confirmOff, setConfirmOff] = useState(false);

  const p: ProviderId = provider || data?.provider || "azure";
  const d = domain || data?.domain || "";
  const req = enforced ?? data?.enforced ?? false;
  const providerName = data?.providers.find((x) => x.id === p)?.name ?? p;
  const badDomain = d ? domainError(d) : null;
  const blocker = req && data ? enforceBlocker(data.session_sso, data.session_email, d, providerName) : null;
  const changed = !!data && (p !== data.provider || normalizeDomain(d) !== (data.domain ?? "") || req !== data.enforced);

  async function save() {
    setBusy(true); setSaveError(null); setSaved(null);
    try {
      const out = await putSso({ provider: p, domain: normalizeDomain(d), enforced: req });
      setSaved(out.enforced ? `Single sign-on is now required for @${out.domain}.` : `People at @${out.domain} can now sign in with ${out.provider_name}.`);
      setProvider(""); setDomain(""); setEnforced(null); reload();
    } catch (e) { setSaveError(e); } finally { setBusy(false); }
  }

  async function turnOff() {
    setBusy(true); setSaveError(null); setSaved(null);
    try { await deleteSso(); setSaved("Single sign-on is off. Everyone signs in with email."); setConfirmOff(false); reload(); }
    catch (e) { setSaveError(e); setConfirmOff(false); } finally { setBusy(false); }
  }

  const status = !data ? null : !data.configured ? <Badge>Email sign-in</Badge>
    : data.enforced ? <Badge tone="success">SSO required</Badge> : <Badge tone="info">SSO available</Badge>;

  return (
    <Card>
      <CardHeader title="Single sign-on" actions={status}
        subtitle="People at your company domain sign in with your identity provider (OpenID Connect). Email sign-in keeps working until you make SSO required." />
      <div className="space-y-3 px-4 py-3">
        {error != null ? <ErrorNotice error={error} /> : !data ? <ListSkeleton rows={3} label="Loading single sign-on" /> : (
          <>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <Field label="Identity provider">
                <Select value={p} onChange={(e) => setProvider(e.target.value as ProviderId)}>
                  {data.providers.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
                </Select>
              </Field>
              <Field label="Company email domain" hint="The part after @ in your work email. One company per domain.">
                <Input value={d} placeholder="plant.example.com" autoComplete="off" spellCheck={false}
                  onChange={(e) => setDomain(e.target.value)} aria-invalid={!!badDomain} />
              </Field>
            </div>
            {badDomain && <p role="alert" className="text-xs text-danger">{badDomain}</p>}
            <label className="flex min-h-10 items-start gap-3 rounded-md border border-line bg-surface-sunken px-3 py-2">
              <input type="checkbox" className="mt-1 h-4 w-4 accent-accent" checked={req} onChange={(e) => setEnforced(e.target.checked)} />
              <span className="text-sm">
                <span className="font-medium text-ink">Require single sign-on</span>
                <span className="block text-xs text-ink-muted">
                  Password and magic-link sign-in stop working for this company. People who leave lose access when your
                  identity provider disables them. Collector API keys are not affected.
                </span>
              </span>
            </label>
            {blocker && <Notice tone="accent">{blocker}</Notice>}
            <div className="flex flex-wrap items-center gap-3">
              <Button variant="primary" onClick={save} disabled={busy || !d || !!badDomain || !!blocker || !changed}>
                {busy ? "Saving…" : "Save single sign-on"}
              </Button>
              {data.configured && <Button variant="ghost" onClick={() => setConfirmOff(true)} disabled={busy}>Turn off</Button>}
              {data.updated_at && data.configured && <span className="text-xs text-ink-faint">Last changed {fmtTime(data.updated_at)}</span>}
            </div>
            <p className="text-xs text-ink-muted">
              Your session: {data.session_email ?? "unknown address"}{data.session_sso ? ", signed in with single sign-on" : ", signed in with email"}.
              New people still need an invite (Settings &gt; Team) before their first sign-in.
            </p>
            {saved && <Notice tone="success">{saved} The change is in the audit trail.</Notice>}
            {saveError != null && <ErrorNotice error={saveError} />}
          </>
        )}
      </div>
      <ConfirmDialog open={confirmOff} title="Turn off single sign-on?" confirmLabel="Turn off" busy={busy}
        body="Everyone signs in with email and password again. You can turn it back on at any time."
        onConfirm={turnOff} onClose={() => setConfirmOff(false)} />
    </Card>
  );
}

// ---- export ------------------------------------------------------------------------------------------

export function ExportCard() {
  const { data, error, reload } = useLoad(listExports, []);
  const [busy, setBusy] = useState(false);
  const [reqError, setReqError] = useState<unknown>(null);
  const preparing = !!data?.items.some((e) => e.status === "pending");

  useEffect(() => {                                   // the zip is built after the request: poll until it is ready
    if (!preparing) return;
    const t = setTimeout(reload, 3000);
    return () => clearTimeout(t);
  }, [preparing, data, reload]);

  async function ask() {
    setBusy(true); setReqError(null);
    try { await requestExport(); reload(); } catch (e) { setReqError(e); } finally { setBusy(false); }
  }

  return (
    <Card>
      <CardHeader title="Export all company data"
        subtitle="A zip with every table as CSV and JSON, plus your uploaded files. Key and token hashes are left out. The download link works for 24 hours."
        actions={<Button onClick={ask} disabled={busy || preparing}>{busy ? "Requesting…" : preparing ? "Preparing…" : "Request export"}</Button>} />
      <div className="px-4 py-3">
        {error != null ? <ErrorNotice error={error} /> : !data ? (
          <div className="space-y-2" role="status" aria-label="Loading exports">
            <Skeleton className="h-10 w-full" /><Skeleton className="h-10 w-full" />
          </div>
        ) : data.items.length === 0 ? (
          <p className="text-sm text-ink-muted">No exports yet. Request one to get a copy of everything your company has stored.</p>
        ) : (
          <ul className="divide-y divide-line">
            {data.items.map((e) => {
              const st = exportState(e);
              return (
                <li key={e.id} className="flex flex-col items-start gap-2 py-2.5">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone={st.tone}>{st.label}</Badge>
                      <span className="text-sm text-ink">Requested {fmtTime(e.requested_at)}</span>
                    </div>
                    <div className="mt-0.5 text-xs tabular-nums text-ink-muted">
                      {e.status === "failed" ? e.error : e.status === "pending" ? "Building the zip…" : (
                        <>{fmtBytes(e.size_bytes)} · {e.table_count} tables · {e.file_count} files · downloaded {e.downloads}×
                          {e.expires_at && !e.expired && <> · link expires {fmtTime(e.expires_at)}</>}</>
                      )}
                    </div>
                  </div>
                  {st.label === "Ready" && e.download_url && (
                    canDownload()
                      ? <a href={absoluteLink(e.download_url, apiBase())} rel="noreferrer"
                          className="inline-flex min-h-10 items-center justify-center rounded-md border border-line-strong bg-surface px-3 text-sm font-medium text-ink hover:bg-surface-sunken md:min-h-9">Download zip</a>
                      : <span className="text-xs text-ink-faint">Sample data: connect the app to download</span>
                  )}
                </li>
              );
            })}
          </ul>
        )}
        {reqError != null && <ErrorNotice error={reqError} className="mt-3" />}
      </div>
    </Card>
  );
}

// ---- audit trail by date range -----------------------------------------------------------------------

export function AuditExportCard() {
  const [since, setSince] = useState("");             // empty: the last 30 days (resolved on click, no clock in render)
  const [until, setUntil] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const [done, setDone] = useState<string | null>(null);
  const bad = since && until ? rangeError(since, until) : null;

  async function download() {
    const now = Date.now();
    const from = since || isoDay(new Date(now - 30 * 86_400_000));
    const to = until || isoDay(new Date(now));
    const invalid = rangeError(from, to);
    if (invalid) { setErr(new Error(invalid)); return; }
    setBusy(true); setErr(null); setDone(null);
    try { setDone(await downloadAuditRange(from, to)); } catch (e) { setErr(e); } finally { setBusy(false); }
  }

  return (
    <Card>
      <CardHeader title="Audit trail export" subtitle="Every recorded change and request in a date range, as CSV (up to 100,000 rows). Dates are UTC and inclusive." />
      <div className="space-y-3 px-4 py-3">
        <div className="grid grid-cols-2 gap-3">
          <Field label="From" hint="Empty: 30 days ago"><Input type="date" value={since} max={until || undefined} onChange={(e) => setSince(e.target.value)} /></Field>
          <Field label="To" hint="Empty: today"><Input type="date" value={until} min={since || undefined} onChange={(e) => setUntil(e.target.value)} /></Field>
        </div>
        {bad && <p role="alert" className="text-xs text-danger">{bad}</p>}
        <Button onClick={download} disabled={busy || !!bad}>{busy ? "Preparing…" : "Download CSV"}</Button>
        {done && <Notice tone="success">Downloaded {done}.</Notice>}
        {err != null && <ErrorNotice error={err} />}
      </div>
    </Card>
  );
}

// ---- deletion ----------------------------------------------------------------------------------------

export function DeletionCard() {
  const { data, error, reload } = useLoad(listDeletions, []);
  const [reason, setReason] = useState("");
  const [name, setName] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const pending = data ? pendingDeletion(data.items) : null;

  async function submit() {
    setBusy(true); setErr(null);
    try { await requestDeletion({ reason: reason.trim(), confirm_name: name.trim() }); setReason(""); setName(""); reload(); }
    catch (e) { setErr(e); } finally { setBusy(false); setConfirm(false); }
  }

  async function cancel(id: string) {
    setBusy(true); setErr(null);
    try { await cancelDeletion(id); reload(); } catch (e) { setErr(e); } finally { setBusy(false); }
  }

  return (
    <Card className="border-danger/40">
      <CardHeader title="Delete this company"
        subtitle="Removes every record, file reference and the audit trail after a 7-day hold. Export your data first." />
      <div className="space-y-3 px-4 py-3">
        {error != null ? <ErrorNotice error={error} /> : !data ? <ListSkeleton rows={2} label="Loading deletion requests" /> : pending ? (
          <div className="space-y-3">
            <Notice tone="danger">
              Deletion requested {fmtTime(pending.requested_at)}. It runs {fmtTime(pending.hold_until)} ({holdLeft(pending.hold_until)} left)
              unless an owner or admin cancels it. Reason: {pending.reason}
            </Notice>
            <Button onClick={() => cancel(pending.id)} disabled={busy}>{busy ? "Cancelling…" : "Cancel deletion"}</Button>
          </div>
        ) : (
          <>
            <Field label="Reason" hint="Kept with the request in the audit trail.">
              <Input value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} placeholder="Pilot finished" />
            </Field>
            <Field label="Type the company name to confirm">
              <Input value={name} maxLength={200} onChange={(e) => setName(e.target.value)} autoComplete="off" />
            </Field>
            <Button variant="danger" onClick={() => setConfirm(true)} disabled={busy || !reason.trim() || !name.trim()}>Request deletion</Button>
            {data.items.length > 0 && (
              <p className="text-xs text-ink-muted">
                Earlier requests: {data.items.map((x) => `${x.status} ${fmtTime(x.requested_at)}`).join("; ")}.
              </p>
            )}
          </>
        )}
        {err != null && <ErrorNotice error={err} />}
      </div>
      <ConfirmDialog open={confirm} title="Request deletion of this company?" confirmLabel="Request deletion" busy={busy}
        body="Nothing is deleted for 7 days. Any owner or admin can cancel during that time. After that, every record of this company is removed and cannot be restored; we keep only a proof of deletion (company name, dates, row counts)."
        onConfirm={submit} onClose={() => setConfirm(false)} />
    </Card>
  );
}

// ---- how long readings are kept (brief 293) ---------------------------------------------------------

export function RetentionCard() {
  const { data, error, reload } = useLoad(getRetention, []);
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
    try { await putRetention({ raw_days: r, minute_days: m, hour_days: h }); setSaved(true); setRaw(null); setMinute(null); setHour(null); reload(); }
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
          <Field label="Raw readings (days)" hint="1 to 60"><Input type="number" min={1} max={60} value={raw ?? data.raw_days} onChange={(e) => setRaw(e.target.value)} /></Field>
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
