"use client";
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { JobProgress } from "@/components/ui/job-progress";
import { Badge, Button, ButtonLink, Card, CardHeader } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { ConfirmDialog, ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import type { JobState } from "@/lib/types";
import { disconnectIntegration, listIntegrations, runSync, testConnection } from "./api";
import { agoLabel, countRows, isConnected, statusBadge } from "./logic";
import { TestResult } from "./setup-view";
import type { Integration, IntegrationKindInfo, IntegrationTestOut } from "./types";
import { FILE_GUIDES, FILE_VENDORS } from "./vendors";

const READ_ONLY = "Read-only: we read assets, locations, parts and work orders. Nothing is ever written back to your CMMS.";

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

export const setupHref = (vendor: string) => `/settings/integrations?setup=${vendor}`;

function IntegrationCard({ info, item, onChanged }: { info: IntegrationKindInfo; item?: Integration; onChanged: () => void }) {
  const [tested, setTested] = useState<IntegrationTestOut | null>(null);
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

  async function test() {
    if (!item) return;
    setBusy(true); setError(null); setTested(null);
    try { setTested(await testConnection({ integration_id: item.id })); } catch (e) { setError(e); } finally { setBusy(false); }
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
              <Button onClick={test} disabled={busy}>Test connection</Button>
              <ButtonLink href={setupHref(info.kind)}>Replace key</ButtonLink>
              <Button variant="danger" onClick={() => setConfirming(true)} disabled={busy}>Disconnect</Button>
            </>
          ) : (
            <ButtonLink variant="primary" href={setupHref(info.kind)}>Set up {info.label}</ButtonLink>
          )}
        </div>
      </div>
      {connected && item && (
        <div className="space-y-3 px-4 py-3">
          {job && job !== "succeeded" && <JobProgress state={job} />}
          {error != null && <ErrorNotice error={error} />}
          {tested && <TestResult result={tested} />}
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
      <ConfirmDialog open={confirming} busy={busy} onClose={() => setConfirming(false)} onConfirm={disconnect}
        title={`Disconnect ${info.label}?`}
        body="Daily syncs stop and the stored key is deleted. Machines and work orders already brought in stay. Nothing changes in your CMMS."
        confirmLabel="Disconnect" />
    </Card>
  );
}

function FileVendors() {
  return (
    <Card>
      <CardHeader title="Other CMMS: bring a file" subtitle="No live connection for these yet. Export two reports and upload them; nothing is written back." />
      <ul className="grid gap-2 px-4 py-3 sm:grid-cols-2 lg:grid-cols-3">
        {FILE_VENDORS.map((v) => (
          <li key={v}>
            <Link href={setupHref(v)} className="flex min-h-10 items-center justify-between gap-2 rounded-md border border-line px-3 py-2 text-sm text-ink hover:bg-surface-sunken">
              <span className="font-medium">{FILE_GUIDES[v].label}</span>
              <span className="text-xs text-ink-muted">How to export →</span>
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  );
}

export function IntegrationsView() {
  const { data, error, reload } = useLoad(listIntegrations, []);
  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-base font-semibold text-ink">Integrations</h2>
        <p className="mt-0.5 text-sm text-ink-muted">Connect your CMMS so machines and work orders stay current without exports. {READ_ONLY} Owners and admins only. Live: MaintainX and Fiix. Others: a file export.</p>
      </div>
      {error != null ? <ErrorNotice error={error} /> : !data ? <ListSkeleton rows={3} label="Loading integrations" /> : (
        data.kinds.map((k) => (
          <IntegrationCard key={k.kind} info={k} item={data.items.find((i) => i.kind === k.kind)} onChanged={reload} />
        ))
      )}
      <FileVendors />
    </div>
  );
}
