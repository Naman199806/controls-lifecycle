"use client";
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { STAFF_READ } from "@/features/access/logic";
import { useMayRead } from "@/features/access/may-read";
import { JobProgress } from "@/components/ui/job-progress";
import { Badge, Button, Card, CardHeader, cx, EmptyState, Field, Input, Select } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { ConfirmDialog, Dialog, ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import type { JobState } from "@/lib/types";
import { confirmLink, connectPartner, disconnectPartner, listLinks, listPartners, machineOptions, rejectLink, runPartnerSync } from "./api";
import { agoLabel, connectBody, countRows, emptyForm, isConnected, linkBadge, partnerReviewTargets, shortRev, sortForReview, statusBadge, validateConnect, type ConnectForm, type KeyMode } from "./logic";
import type { Connection, MachineOption, PartnerInfo, PartnerLink } from "./types";

const READ_ONLY = "Read-only: we only read from Copia and SPARETECH. Nothing is ever written back, confirmed or rejected in their systems.";

function ConnectDialog({ info, vault, replacing, onClose, onDone }: {
  info: PartnerInfo; vault: boolean; replacing: boolean; onClose: () => void; onDone: () => void;
}) {
  // Brief 392: a secret our host holds is Racklore's to name; a company pastes its own token.
  const staff = useMayRead(STAFF_READ) === true;
  const [picked, setMode] = useState<KeyMode | null>(null);
  const mode: KeyMode = picked ?? (vault || !staff ? "paste" : "env");
  const [form, setForm] = useState<ConnectForm>(emptyForm());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const invalid = validateConnect(info.partner, mode, form);
  const set = (k: keyof ConnectForm) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const copia = info.partner === "copia";

  function close() { setForm(emptyForm()); setError(null); setBusy(false); onClose(); }

  return (
    <Dialog open onClose={close} title={`${replacing ? "Replace token for" : "Connect"} ${info.label}`} description={READ_ONLY}>
      <form className="space-y-4" onSubmit={async (e) => {
        e.preventDefault();
        if (invalid) { setError(new Error(invalid)); return; }
        setBusy(true); setError(null);
        try { await connectPartner(connectBody(info.partner, mode, form)); setForm(emptyForm()); close(); onDone(); }
        catch (err) { setError(err); } finally { setBusy(false); }
      }}>
        {copia ? (
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Copia organization" hint="The organization name in your Copia address.">
              <Input required value={form.org} onChange={set("org")} placeholder="acme-foods" autoComplete="off" spellCheck={false} />
            </Field>
            <Field label="Copia address" hint="Leave empty for Copia's cloud (https://app.copia.io).">
              <Input value={form.baseUrl} onChange={set("baseUrl")} placeholder="https://app.copia.io" inputMode="url" autoComplete="off" />
            </Field>
          </div>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Environment">
              <Select value={form.environment} onChange={set("environment")}>
                <option value="production">Production</option>
                <option value="sandbox">Sandbox</option>
              </Select>
            </Field>
            <Field label="Plant codes (optional)" hint="Only read SPARETECH changes for these plants, e.g. 1000, 2000.">
              <Input value={form.plants} onChange={set("plants")} placeholder="1000" autoComplete="off" />
            </Field>
            <Field label="Lifecycle attribute (optional)" hint="Only if your SPARETECH export mapping carries one. Shown as a cited source, never a verdict.">
              <Input value={form.lifecycleField} onChange={set("lifecycleField")} placeholder="LIFECYCLE" className="font-mono" autoComplete="off" />
            </Field>
            <Field label="Classification attribute (optional)" hint="For example an ECLASS attribute in your export mapping.">
              <Input value={form.classificationField} onChange={set("classificationField")} placeholder="ECLASS" className="font-mono" autoComplete="off" />
            </Field>
          </div>
        )}
        <fieldset>
          <legend className="mb-1 text-xs font-medium text-ink">Where the token lives</legend>
          <div className="grid gap-2 sm:grid-cols-2">
            {([
              { id: "paste", label: copia ? "Paste the token" : "Paste the credentials", hint: vault ? "Stored encrypted in Supabase Vault." : "Not available: this server has no Supabase Vault.", disabled: !vault },
              { id: "env", label: "Use a host secret", hint: "Your operator sets an environment variable on the server; you enter its name." },
            ] as { id: KeyMode; label: string; hint: string; disabled?: boolean }[]).filter((m) => m.id !== "env" || staff).map((m) => (
              <label key={m.id} className={cx("flex min-h-10 cursor-pointer items-start gap-2 rounded-md border px-3 py-2 text-sm",
                m.disabled ? "cursor-not-allowed border-line text-ink-faint" : mode === m.id ? "border-accent bg-accent-soft text-ink" : "border-line text-ink-muted hover:bg-surface-sunken")}>
                <input type="radio" name="token-mode" className="mt-1 accent-accent" checked={mode === m.id} disabled={m.disabled} onChange={() => setMode(m.id)} />
                <span><span className="block font-medium">{m.label}</span><span className="block text-xs">{m.hint}</span></span>
              </label>
            ))}
          </div>
        </fieldset>
        {mode === "paste" ? (
          <Field label={copia ? "Copia token" : "SPARETECH client_id:client_secret"} hint={info.key_hint}>
            <Input required type="password" autoComplete="off" spellCheck={false} className="font-mono" value={form.token} onChange={set("token")} />
          </Field>
        ) : (
          <Field label="Host secret name" hint="Must start with PARTNER_. The token itself never passes through this page.">
            <Input required autoComplete="off" spellCheck={false} className="font-mono" value={form.secretEnv}
              onChange={(e) => setForm((f) => ({ ...f, secretEnv: e.target.value.toUpperCase() }))} placeholder={`PARTNER_${info.partner.toUpperCase()}_PLANT`} />
          </Field>
        )}
        <Notice tone="info">After you connect, the token is never shown again, not even to admins. To change it, replace it.</Notice>
        {error != null && <ErrorNotice error={error} />}
        <div className="flex flex-wrap justify-end gap-2 border-t border-line pt-3">
          <Button onClick={close}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={busy || !!invalid} title={invalid ?? ""}>{busy ? "Connecting…" : replacing ? "Replace token" : "Connect"}</Button>
        </div>
      </form>
    </Dialog>
  );
}

function Counts({ c }: { c: Connection }) {
  const rows = countRows(c.partner, c.counts);
  if (!rows.length) return <p className="text-sm text-ink-muted">No sync yet. Run the first sync to see what {c.label} has.</p>;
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

function Sources({ info }: { info: PartnerInfo }) {
  return (
    <details className="rounded-md border border-line px-3 py-2 text-xs text-ink-muted">
      <summary className="cursor-pointer select-none font-medium text-ink">What we read, and from where</summary>
      <p className="mt-2">{info.reads}. Built only from {info.label}&apos;s published API documentation:</p>
      <ul className="mt-1 list-disc pl-5">
        {info.sources.map((s) => <li key={s.url}><a className="text-accent-strong underline-offset-2 hover:underline" href={s.url} target="_blank" rel="noreferrer">{s.label}</a></li>)}
      </ul>
      <p className="mt-2 font-medium text-ink">Not offered by their API, so we do not do it</p>
      <ul className="mt-1 list-disc pl-5">{info.not_available.map((n) => <li key={n}>{n}</li>)}</ul>
    </details>
  );
}

function LinkRow({ l, machines, onChanged }: { l: PartnerLink; machines: MachineOption[]; onChanged: () => void }) {
  const [pick, setPick] = useState(l.machine_id ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const badge = linkBadge(l.status);
  const material = l.object_kind === "material";
  const open = l.status === "proposed" || l.status === "needs_review" || l.status === "unmatched";

  async function act(fn: () => Promise<unknown>) {
    setBusy(true); setError(null);
    try { await fn(); onChanged(); } catch (e) { setError(e); } finally { setBusy(false); }
  }

  return (
    <li className="space-y-2 px-4 py-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 flex-1 basis-64">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-medium text-ink">{l.partner_name ?? l.partner_ref}</span>
            <Badge tone={badge.tone}>{badge.label}</Badge>
            <span className="text-xs text-ink-faint">{material ? "SPARETECH material" : l.object_kind === "device" ? "DeviceLink device" : "Repository"}</span>
          </div>
          <p className="mt-0.5 font-mono text-xs text-ink-muted">{l.partner_ref}</p>
          {material ? (
            <p className="mt-1 text-xs text-ink-muted">
              SPARETECH: {String(l.attributes.manufacturer ?? "no manufacturer")} · <span className="font-mono">{String(l.attributes.part_number ?? "")}</span>
              {l.attributes.citation ? <> · {String(l.attributes.citation)}</> : null}
            </p>
          ) : l.machine_name ? (
            <p className="mt-1 text-xs text-ink-muted">
              {l.status === "proposed" ? "Fixed name rule proposes" : "Mapped to"} <span className="font-medium text-ink">{l.machine_name}</span>
              {l.match_score != null && l.status === "proposed" ? <> · score {l.match_score.toFixed(2)}</> : null}
              {l.last_revision ? <> · last revision <span className="font-mono">{shortRev(l.last_revision)}</span></> : null}
            </p>
          ) : null}
          {l.match_reason && <p className="mt-1 text-xs text-ink-muted">Why: {l.match_reason}</p>}
        </div>
        {open && (
          <div className="flex flex-wrap items-center gap-2">
            {!material && (
              <label className="sr-only" htmlFor={`pick-${l.id}`}>Machine for {l.partner_name}</label>
            )}
            {!material && (
              <Select id={`pick-${l.id}`} value={pick} onChange={(e) => setPick(e.target.value)} className="w-44">
                <option value="">Pick a machine…</option>
                {machines.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
              </Select>
            )}
            <Button variant="primary" size="sm" disabled={busy || (!material && !pick)} onClick={() => act(() => confirmLink(l.id, material ? undefined : pick || undefined))}>
              {material ? "Confirm match" : "Confirm"}
            </Button>
            <Button size="sm" disabled={busy} onClick={() => act(() => rejectLink(l.id))}>Reject</Button>
          </div>
        )}
      </div>
      {material && l.status === "needs_review" && (
        <p className="text-xs text-ink-faint">Confirming keeps your part as it is and shows SPARETECH&apos;s values beside it as a cited source.</p>
      )}
      {error != null && <ErrorNotice error={error} />}
    </li>
  );
}

function ReviewList({ c }: { c: Connection }) {
  const [all, setAll] = useState(false);
  const { data, error, reload } = useLoad(() => listLinks(c.id, !all), [c.id, all, c.last_sync_at]);
  const { data: machines } = useLoad(() => (c.partner === "copia" ? machineOptions() : Promise.resolve([])), [c.partner]);
  return (
    <div className="rounded-md border border-line">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-2">
        <h3 className="text-sm font-semibold text-ink">{c.partner === "copia" ? "Copia objects and machines" : "SPARETECH matches"}</h3>
        <label className="flex items-center gap-2 text-xs text-ink-muted">
          <input type="checkbox" className="accent-accent" checked={all} onChange={(e) => setAll(e.target.checked)} /> Show all, not only what needs review
        </label>
      </div>
      {error != null ? <div className="p-3"><ErrorNotice error={error} /></div> : !data ? <div className="p-3"><ListSkeleton rows={2} label="Loading links" /></div>
        : !data.items.length ? (
          <EmptyState title={all ? "Nothing linked yet" : "Nothing waits for review"}
            body={c.partner === "copia" ? "Proposals appear after a sync: a fixed rule matches Copia names to your machines and a person confirms."
              : "Conflicts appear here when SPARETECH and your storeroom disagree on a part. Nothing is overwritten."} />
        ) : (
          <ul className="divide-y divide-line">
            {sortForReview(data.items).map((l) => <LinkRow key={l.id} l={l} machines={machines ?? []} onChanged={reload} />)}
          </ul>
        )}
    </div>
  );
}

/**
 * Partner proposals on /review: Copia name matches and SPARETECH conflicts waiting for a person, with the same
 * confirm / reject as Settings > Integrations > Partners. Renders nothing when no partner has anything waiting.
 */
export function PartnerReviewPanel() {
  const { data } = useLoad(() => listPartners(), []);
  const targets = partnerReviewTargets(data?.items ?? []);
  if (!targets.length) return null;
  return (
    <Card aria-labelledby="partner-review-title">
      <CardHeader title={<span id="partner-review-title">Partner proposals</span>}
        subtitle="Copia objects matched to machines by name, and SPARETECH parts that disagree with your storeroom. Nothing is applied until someone confirms it."
        actions={<Link href="/settings/integrations/partners" className="text-sm text-accent-strong underline-offset-2 hover:underline">Partner settings</Link>} />
      <div className="space-y-3 p-4">
        {targets.map((c) => <ReviewList key={c.id} c={c} />)}
      </div>
    </Card>
  );
}

function PartnerCard({ info, item, vault, onChanged }: { info: PartnerInfo; item?: Connection; vault: boolean; onChanged: () => void }) {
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
    try { await runPartnerSync(item.id, setJob); } catch (e) { setError(e); setJob("failed"); } finally { setBusy(false); onChanged(); }
  }

  async function disconnect() {
    if (!item) return;
    setBusy(true); setError(null);
    try { await disconnectPartner(item.id); setConfirming(false); onChanged(); } catch (e) { setConfirming(false); setError(e); } finally { setBusy(false); }
  }

  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-4 py-3">
        <div className="min-w-0 flex-1 basis-64">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-sm font-semibold text-ink">{info.label}</h2>
            {badge && <Badge tone={badge.tone}>{badge.label}</Badge>}
            {connected && item && item.waiting_for_review > 0 && <Badge tone="accent">{item.waiting_for_review} to review</Badge>}
          </div>
          <p className="mt-0.5 text-xs text-ink-muted">
            {connected && item ? (
              <>{item.account_label} · Last sync: <span title={item.last_sync_at ?? ""}>{agoLabel(item.last_sync_at)}</span> · {item.secret_source === "vault" ? "Token stored in Supabase Vault" : <>Host secret <span className="font-mono text-ink">{item.secret_env}</span></>}</>
            ) : info.reads}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {connected ? (
            <>
              <Button variant="primary" onClick={sync} disabled={syncing}>{syncing ? "Syncing…" : "Sync now"}</Button>
              <Button onClick={() => setConnecting(true)} disabled={busy}>Replace token</Button>
              <Button variant="danger" onClick={() => setConfirming(true)} disabled={busy}>Disconnect</Button>
            </>
          ) : (
            <Button variant="primary" onClick={() => setConnecting(true)}>Connect {info.label}</Button>
          )}
        </div>
      </div>
      <div className="space-y-3 px-4 py-3">
        {connected && item && (
          <>
            {job && job !== "succeeded" && <JobProgress state={job} />}
            {error != null && <ErrorNotice error={error} />}
            {item.status === "error" && (
              <Notice tone="danger">
                Last sync failed{item.last_error_code ? <> (<span className="font-mono text-xs">{item.last_error_code}</span>)</> : null}: {item.last_error ?? "see the worker log"}. What was synced before is unchanged.
              </Notice>
            )}
            <Counts c={item} />
            <ReviewList c={item} />
          </>
        )}
        {!connected && item?.status === "disconnected" && (
          <p className="text-xs text-ink-muted">Disconnected {agoLabel(item.updated_at)}. Links, PLC versions and cited part data it brought in stay; connect again to resume.</p>
        )}
        <Sources info={info} />
      </div>
      {connecting && <ConnectDialog info={info} vault={vault} replacing={connected} onClose={() => setConnecting(false)} onDone={onChanged} />}
      <ConfirmDialog open={confirming} busy={busy} onClose={() => setConfirming(false)} onConfirm={disconnect}
        title={`Disconnect ${info.label}?`}
        body={`Daily syncs stop and the stored token is deleted. What ${info.label} brought in stays. Nothing changes in ${info.label}.`}
        confirmLabel="Disconnect" />
    </Card>
  );
}

export function PartnersView() {
  const { data, error, reload } = useLoad(listPartners, []);
  return (
    <div className="space-y-4">
      <div>
        <p className="text-xs text-ink-muted"><Link className="text-accent-strong underline-offset-2 hover:underline" href="/settings/integrations">Integrations</Link> / Partners</p>
        <h2 className="mt-1 text-base font-semibold text-ink">Partners: Copia and SPARETECH</h2>
        <p className="mt-0.5 text-sm text-ink-muted">
          Bring in PLC program revisions from Copia and cleaned spare-part data from SPARETECH without uploading files. {READ_ONLY} Fixed rules propose matches and a person confirms; SPARETECH lifecycle text is shown as a cited source, and our own rules still decide verdicts. Owners and admins only.
        </p>
      </div>
      {error != null ? <ErrorNotice error={error} /> : !data ? <ListSkeleton rows={3} label="Loading partners" /> : (
        data.partners.map((p) => (
          <PartnerCard key={p.partner} info={p} item={data.items.find((i) => i.partner === p.partner)} vault={data.vault_available} onChanged={reload} />
        ))
      )}
    </div>
  );
}
