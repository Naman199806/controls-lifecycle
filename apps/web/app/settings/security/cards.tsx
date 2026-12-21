"use client";
/** Settings > Security (brief 111): single sign-on and the audit trail by date range. Export, deletion and retention
 *  are features/admin-data (brief 303). */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Field, Input, Select } from "@/components/ui/primitives";
import { fmtTime } from "@/features/compliance/logic";
import { useLoad } from "@/features/plants/use-load";
import { ConfirmDialog, ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import { deleteSso, downloadAuditRange, getSso, putSso } from "./api";
import { domainError, enforceBlocker, isoDay, normalizeDomain, rangeError } from "./logic";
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
