"use client";
import { useState } from "react";
import { FormField } from "@/components/form";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, cx, EmptyState, Field, Input, Td, Th } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { ConfirmDialog, CopyField, Dialog, ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import type { ApiKey } from "@/lib/types";
import { createKey, listKeys, revokeKey } from "./api";
import { GRANTABLE_SCOPES, isRevoked, lastUsedLabel, sortKeys, validateKeyInput } from "./logic";

/** Create form, then the one-time key in the same dialog. */
function CreateKeyDialog({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: () => void }) {
  const [name, setName] = useState("");
  const [scopes, setScopes] = useState<string[]>(["read"]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [created, setCreated] = useState<{ key: string; name: string } | null>(null);
  const invalid = validateKeyInput(name, scopes);
  const [nameTouched, setNameTouched] = useState(false);
  const dirty = name !== "" || scopes.length !== 1 || scopes[0] !== "read";
  const toggle = (s: string) => setScopes((cur) => (cur.includes(s) ? cur.filter((x) => x !== s) : [...cur, s]));

  function close() {
    setName(""); setScopes(["read"]); setError(null); setCreated(null); setBusy(false);
    onClose();
  }

  if (created) {
    return (
      <Dialog open={open} onClose={close} title={`Key created: ${created.name}`}
        description="Paste it into the collector or script now."
        footer={<Button variant="primary" onClick={close}>I saved the key</Button>}>
        <CopyField label="New API key" value={created.key} />
        <Notice tone="accent">This key is shown only once and cannot be recovered. If you lose it, revoke it and create a new one.</Notice>
      </Dialog>
    );
  }

  return (
    <Dialog open={open} dirty={dirty && !busy} onClose={close} title="Create API key"
      description="Keys let machines (the on-site collector, scripts) call the API for this company. Give each key the least it needs.">
      <form className="space-y-4" onSubmit={async (e) => {
        e.preventDefault();
        if (invalid) { setError(new Error(invalid)); return; }
        setBusy(true); setError(null);
        try {
          const r = await createKey({ name: name.trim(), scopes });
          setCreated({ key: r.key, name: r.record.name });
          onCreated();
        } catch (err) { setError(err); } finally { setBusy(false); }
      }}>
        <FormField id="api-key-name" label="Name" required hint="Where the key runs, so you know what breaks if you revoke it."
          error={nameTouched && !name.trim() ? "Give the key a name, for example the collector PC it runs on." : null}>
          <Input required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} onBlur={() => setNameTouched(true)} placeholder="Collector – Akron line 3 PC" autoFocus />
        </FormField>
        <fieldset>
          <legend className="mb-1 text-xs font-medium text-ink">Scopes</legend>
          <div className="grid grid-cols-2 gap-1 sm:grid-cols-3">
            {GRANTABLE_SCOPES.map((s) => (
              <label key={s} className={cx("flex min-h-10 cursor-pointer items-center gap-2 rounded-md border px-2 font-mono text-xs",
                scopes.includes(s) ? "border-accent bg-accent-soft text-ink" : "border-line text-ink-muted hover:bg-surface-sunken")}>
                <input type="checkbox" className="accent-accent" checked={scopes.includes(s)} onChange={() => toggle(s)} />{s}
              </label>
            ))}
          </div>
        </fieldset>
        {error != null && <ErrorNotice error={error} />}
        <div className="flex flex-wrap justify-end gap-2 border-t border-line pt-3">
          <Button onClick={close}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={busy || !!invalid} title={invalid ?? ""}>{busy ? "Creating…" : "Create key"}</Button>
        </div>
      </form>
    </Dialog>
  );
}

function KeyStatus({ k }: { k: ApiKey }) {
  return isRevoked(k) ? <Badge tone="danger">Revoked {k.revoked_at!.slice(0, 10)}</Badge> : <Badge tone="success">Active</Badge>;
}

function Scopes({ scopes }: { scopes: string[] }) {
  return <span className="flex flex-wrap gap-1">{scopes.map((s) => <span key={s} className="rounded bg-surface-sunken px-1.5 py-0.5 font-mono text-xs text-ink-muted">{s}</span>)}</span>;
}

export function ApiKeysView() {
  const { data, error, reload } = useLoad(listKeys, []);
  const [creating, setCreating] = useState(false);
  const [revoking, setRevoking] = useState<ApiKey | null>(null);
  const [busy, setBusy] = useState(false);
  const [revokeError, setRevokeError] = useState<unknown>(null);

  async function revoke() {
    if (!revoking) return;
    setBusy(true); setRevokeError(null);
    try { await revokeKey(revoking.id); setRevoking(null); reload(); } catch (e) { setRevoking(null); setRevokeError(e); } finally { setBusy(false); }
  }

  const keys = data ? sortKeys(data) : null;
  const createBtn = <Button variant="primary" onClick={() => setCreating(true)}>Create API key</Button>;

  return (
    <div className="space-y-4">
      <Card>
        <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-4 py-3">
          <div className="min-w-0 flex-1 basis-64">
            <h2 className="text-sm font-semibold text-ink">API keys</h2>
            <p className="mt-0.5 text-xs text-ink-muted">For the on-site collector and scripts. Keys can read and upload; none can write to a PLC, MES or CMMS. Owners and admins only.</p>
          </div>
          {keys && keys.length > 0 && createBtn}
        </div>
        <div className="px-4 py-3">
          {revokeError != null && <div className="mb-3"><ErrorNotice error={revokeError} /></div>}
          {error != null ? <ErrorNotice error={error} /> : !keys ? <ListSkeleton label="Loading API keys" /> : keys.length === 0 ? (
            <EmptyState title="No API keys yet"
              body="Create a key for each machine that sends files, such as the collector PC on a line. You see the key once, then paste it into the collector."
              action={createBtn} />
          ) : (
            <>
              <ul className="space-y-2 md:hidden">
                {keys.map((k) => (
                  <li key={k.id} className={cx("rounded-lg border border-line px-4 py-3", isRevoked(k) ? "bg-surface-sunken text-ink-muted" : "bg-surface")}>
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <p className="truncate font-medium">{k.name}</p>
                        <p className="font-mono text-xs text-ink-muted">{k.prefix}…</p>
                      </div>
                      <KeyStatus k={k} />
                    </div>
                    <div className="mt-2"><Scopes scopes={k.scopes} /></div>
                    <div className="mt-2 flex items-center justify-between text-xs text-ink-muted">
                      <span title={k.last_used_at ?? ""}>Last used: {lastUsedLabel(k)}</span>
                      {!isRevoked(k) && <Button variant="danger" className="h-10" onClick={() => setRevoking(k)}>Revoke</Button>}
                    </div>
                  </li>
                ))}
              </ul>
              <div className="hidden overflow-hidden rounded-lg border border-line md:block">
                <table className="w-full border-collapse text-sm">
                  <thead><tr><Th>Name</Th><Th>Prefix</Th><Th>Scopes</Th><Th>Last used</Th><Th>Status</Th><Th><span className="sr-only">Actions</span></Th></tr></thead>
                  <tbody>
                    {keys.map((k) => (
                      <tr key={k.id} className={cx("last:[&>td]:border-b-0", isRevoked(k) && "text-ink-faint")}>
                        <Td className={cx("font-medium", isRevoked(k) && "text-ink-muted")}>{k.name}</Td>
                        <Td className="font-mono text-xs">{k.prefix}…</Td>
                        <Td><Scopes scopes={k.scopes} /></Td>
                        <Td className="tabular-nums" title={k.last_used_at ?? ""}>{lastUsedLabel(k)}</Td>
                        <Td><KeyStatus k={k} /></Td>
                        <Td className="text-right">{!isRevoked(k) && <Button size="sm" variant="danger" onClick={() => setRevoking(k)}>Revoke</Button>}</Td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      </Card>

      <CreateKeyDialog open={creating} onClose={() => setCreating(false)} onCreated={reload} />
      <ConfirmDialog open={!!revoking} busy={busy} onClose={() => setRevoking(null)} onConfirm={revoke}
        title={`Revoke "${revoking?.name ?? ""}"?`}
        body="Anything using this key stops working immediately. This cannot be undone; create a new key if you need access again."
        confirmLabel="Revoke key" />
    </div>
  );
}
