"use client";
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { JobProgress } from "@/components/ui/job-progress";
import { Badge, Button, Card, cx, Field, Input } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { ConfirmDialog, Dialog, ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import type { JobState } from "@/lib/types";
import { connectIntegration, disconnectIntegration, listIntegrations, runSync } from "./api";
import { agoLabel, connectBody, countRows, isConnected, statusBadge, validateConnect, type KeyMode } from "./logic";
import type { Integration, IntegrationKindInfo } from "./types";

const READ_ONLY = "Read-only: we read assets, locations, parts and work orders. Nothing is ever written back to your CMMS.";

function ConnectDialog({ info, vault, replacing, onClose, onDone }: {
  info: IntegrationKindInfo | null; vault: boolean; replacing: boolean; onClose: () => void; onDone: () => void;
}) {
  const [mode, setMode] = useState<KeyMode>(vault ? "paste" : "env");
  const [apiKey, setApiKey] = useState("");
  const [secretEnv, setSecretEnv] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  if (!info) return null;
  const form = { apiKey, secretEnv, baseUrl };
  const invalid = validateConnect(info.kind, mode, form);

  function close() {
    setApiKey(""); setSecretEnv(""); setBaseUrl(""); setError(null); setBusy(false); setMode(vault ? "paste" : "env");
    onClose();
  }

  const modes: { id: KeyMode; label: string; hint: string; disabled?: boolean }[] = [
    { id: "paste", label: "Paste the key", hint: vault ? "Stored encrypted in Supabase Vault." : "Not available: this server has no Supabase Vault.", disabled: !vault },
    { id: "env", label: "Use a host secret", hint: "Your operator sets an environment variable on the server; you enter its name." },
  ];

  return (
    <Dialog open onClose={close} title={`${replacing ? "Replace key for" : "Connect"} ${info.label}`} description={READ_ONLY}>
      <form className="space-y-4" onSubmit={async (e) => {
        e.preventDefault();
        if (invalid) { setError(new Error(invalid)); return; }
        setBusy(true); setError(null);
        try {
          await connectIntegration(connectBody(info.kind, mode, form));
          setApiKey("");
          close();
          onDone();
        } catch (err) { setError(err); } finally { setBusy(false); }
      }}>
        {info.needs_base_url && (
          <Field label="Fiix address" hint="The address you sign in at, for example https://acme.macmms.com.">
            <Input required value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} placeholder="https://acme.macmms.com" inputMode="url" autoComplete="off" />
          </Field>
        )}
        <fieldset>
          <legend className="mb-1 text-xs font-medium text-ink">Where the key lives</legend>
          <div className="grid gap-2 sm:grid-cols-2">
            {modes.map((m) => (
              <label key={m.id} className={cx("flex min-h-10 cursor-pointer items-start gap-2 rounded-md border px-3 py-2 text-sm",
                m.disabled ? "cursor-not-allowed border-line text-ink-faint" : mode === m.id ? "border-accent bg-accent-soft text-ink" : "border-line text-ink-muted hover:bg-surface-sunken")}>
                <input type="radio" name="key-mode" className="mt-1 accent-accent" checked={mode === m.id} disabled={m.disabled} onChange={() => setMode(m.id)} />
                <span><span className="block font-medium">{m.label}</span><span className="block text-xs">{m.hint}</span></span>
              </label>
            ))}
          </div>
        </fieldset>
        {mode === "paste" ? (
          <Field label={`${info.label} API key`} hint={info.key_hint}>
            <Input required type="password" autoComplete="off" spellCheck={false} className="font-mono" value={apiKey} onChange={(e) => setApiKey(e.target.value)} />
          </Field>
        ) : (
          <Field label="Host secret name" hint="Must start with CMMS_. The key itself never passes through this page.">
            <Input required autoComplete="off" spellCheck={false} className="font-mono" value={secretEnv} onChange={(e) => setSecretEnv(e.target.value.toUpperCase())} placeholder={`CMMS_${info.kind.toUpperCase()}_PLANT`} />
          </Field>
        )}
        <Notice tone="info">After you connect, the key is never shown again, not even to admins. To change it, replace it.</Notice>
        {error != null && <ErrorNotice error={error} />}
        <div className="flex flex-wrap justify-end gap-2 border-t border-line pt-3">
          <Button onClick={close}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={busy || !!invalid} title={invalid ?? ""}>{busy ? "Connecting…" : replacing ? "Replace key" : "Connect"}</Button>
        </div>
      </form>
    </Dialog>
  );
}

function KeySource({ i }: { i: Integration }) {
  if (i.secret_source === "vault") return <span>Key stored in Supabase Vault</span>;
  if (i.secret_source === "env") return <span>Host secret <span className="font-mono text-xs text-ink">{i.secret_env}</span></span>;
  return <span>No key stored</span>;
}

function Counts({ i }: { i: Integration }) {
  const rows = countRows(i.counts);
  if (!rows.length) return <p className="text-sm text-ink-muted">No sync yet. Run the first sync to bring in assets and work orders.</p>;
  return (
    <dl className="grid grid-cols-2 gap-2 lg:grid-cols-4">
      {rows.map((r) => (
        <div key={r.label} className="rounded-md border border-line bg-surface-sunken px-3 py-2">
          <dt className="text-xs text-ink-muted">{r.label}</dt>
          <dd className="text-lg font-semibold tabular-nums text-ink">{r.value.toLocaleString()}</dd>
          {r.hint && <dd className="text-xs text-ink-faint">{r.hint}</dd>}
        </div>
      ))}
    </dl>
  );
}

function IntegrationCard({ info, item, vault, onChanged }: { info: IntegrationKindInfo; item?: Integration; vault: boolean; onChanged: () => void }) {
  const [connecting, setConnecting] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [job, setJob] = useState<JobState | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const connected = isConnected(item);
  const badge = item ? statusBadge(item.status) : null;
  const syncing = busy || item?.status === "syncing";

  async function sync() {
    if (!item) return;
    setBusy(true); setError(null); setJob("queued");
    try { await runSync(item.id, setJob); } catch (e) { setError(e); setJob("failed"); } finally { setBusy(false); onChanged(); }
  }

  async function disconnect() {
    if (!item) return;
    setBusy(true); setError(null);
    try { await disconnectIntegration(item.id); setConfirming(false); onChanged(); } catch (e) { setConfirming(false); setError(e); } finally { setBusy(false); }
  }

  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-4 py-3">
        <div className="min-w-0 flex-1 basis-64">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-sm font-semibold text-ink">{info.label}</h2>
            {badge && <Badge tone={badge.tone}>{badge.label}</Badge>}
          </div>
          <p className="mt-0.5 text-xs text-ink-muted">
            {connected && item ? <>Last sync: <span title={item.last_sync_at ?? ""}>{agoLabel(item.last_sync_at)}</span>{" · "}<KeySource i={item} />{item.base_url ? <> · <span className="font-mono">{item.base_url}</span></> : null}</>
              : "Assets, locations, parts and work orders, synced daily and on demand."}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {connected ? (
            <>
              <Button variant="primary" onClick={sync} disabled={syncing}>{syncing ? "Syncing…" : "Sync now"}</Button>
              <Button onClick={() => setConnecting(true)} disabled={busy}>Replace key</Button>
              <Button variant="danger" onClick={() => setConfirming(true)} disabled={busy}>Disconnect</Button>
            </>
          ) : (
            <Button variant="primary" onClick={() => setConnecting(true)}>Connect {info.label}</Button>
          )}
        </div>
      </div>
      {connected && item && (
        <div className="space-y-3 px-4 py-3">
          {job && job !== "succeeded" && <JobProgress state={job} />}
          {error != null && <ErrorNotice error={error} />}
          {item.status === "error" && (
            <Notice tone="danger">
              Last sync failed{item.last_error_code ? <> (<span className="font-mono text-xs">{item.last_error_code}</span>)</> : null}: {item.last_error ?? "see the worker log"}. Synced records are unchanged.
            </Notice>
          )}
          <Counts i={item} />
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-ink-muted">
            {item.synced_until && <span>Work orders read up to <span className="tabular-nums text-ink">{item.synced_until.slice(0, 16).replace("T", " ")} UTC</span></span>}
            {(item.counts.needs_review ?? 0) > 0 && <Link className="font-medium text-accent-strong underline-offset-2 hover:underline" href="/review">Review {item.counts.needs_review} machines</Link>}
            {(item.counts.work_orders_imported ?? 0) > 0 && <Link className="font-medium text-accent-strong underline-offset-2 hover:underline" href="/work-orders">Open work orders</Link>}
          </div>
        </div>
      )}
      {!connected && item?.status === "disconnected" && (
        <div className="px-4 py-3 text-xs text-ink-muted">Disconnected {agoLabel(item.updated_at)}. Machines and work orders it brought in stay; connect again to resume syncing.</div>
      )}
      {connecting && <ConnectDialog info={info} vault={vault} replacing={connected} onClose={() => setConnecting(false)} onDone={onChanged} />}
      <ConfirmDialog open={confirming} busy={busy} onClose={() => setConfirming(false)} onConfirm={disconnect}
        title={`Disconnect ${info.label}?`}
        body="Daily syncs stop and the stored key is deleted. Machines and work orders already brought in stay. Nothing changes in your CMMS."
        confirmLabel="Disconnect" />
    </Card>
  );
}

export function IntegrationsView() {
  const { data, error, reload } = useLoad(listIntegrations, []);
  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-base font-semibold text-ink">Integrations</h2>
        <p className="mt-0.5 text-sm text-ink-muted">Connect your CMMS so machines and work orders stay current without exports. {READ_ONLY} Owners and admins only.</p>
      </div>
      {error != null ? <ErrorNotice error={error} /> : !data ? <ListSkeleton rows={3} label="Loading integrations" /> : (
        data.kinds.map((k) => (
          <IntegrationCard key={k.kind} info={k} item={data.items.find((i) => i.kind === k.kind)} vault={data.vault_available} onChanged={reload} />
        ))
      )}
    </div>
  );
}
