"use client";
import { useState } from "react";
import { CopyOnce } from "@/components/ui/copy-once";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Empty, Loading } from "@/components/ui/states";
import { useLoad } from "@/features/plants/use-load";
import { createKey, listKeys, revokeKey } from "./api";
import { GRANTABLE_SCOPES, isRevoked, lastUsedLabel, sortKeys, validateKeyInput } from "./logic";

function CreateForm({ onCreated }: { onCreated: (key: string, name: string) => void }) {
  const [name, setName] = useState("");
  const [scopes, setScopes] = useState<string[]>(["read"]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const invalid = validateKeyInput(name, scopes);
  const toggle = (s: string) => setScopes((cur) => (cur.includes(s) ? cur.filter((x) => x !== s) : [...cur, s]));
  return (
    <form className="space-y-2 border border-slate-300 bg-white p-3" onSubmit={async (e) => {
      e.preventDefault();
      if (invalid) { setError(new Error(invalid)); return; }
      setBusy(true); setError(null);
      try {
        const r = await createKey({ name: name.trim(), scopes });
        onCreated(r.key, r.record.name);
        setName("");
      } catch (err) { setError(err); } finally { setBusy(false); }
    }}>
      <label className="flex flex-col gap-1">
        <span className="text-xs text-slate-600">Name</span>
        <input required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} placeholder="Collector – Akron line 3 PC" className="w-80 border border-slate-400 px-2 py-1" />
      </label>
      <fieldset>
        <legend className="text-xs text-slate-600">Scopes (give the least the key needs)</legend>
        <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
          {GRANTABLE_SCOPES.map((s) => (
            <label key={s} className="flex items-center gap-1 font-mono text-xs">
              <input type="checkbox" checked={scopes.includes(s)} onChange={() => toggle(s)} />{s}
            </label>
          ))}
        </div>
      </fieldset>
      <button type="submit" disabled={busy || !!invalid} title={invalid ?? ""} className="bg-sky-800 px-3 py-1 text-white disabled:opacity-50">{busy ? "Creating…" : "Create key"}</button>
      {error != null && <ErrorNotice error={error} />}
    </form>
  );
}

export function ApiKeysView() {
  const { data, error, reload } = useLoad(listKeys, []);
  const [created, setCreated] = useState<{ key: string; name: string } | null>(null);
  const [revokeError, setRevokeError] = useState<unknown>(null);

  async function revoke(id: string, name: string) {
    if (!window.confirm(`Revoke "${name}"? Anything using this key stops working immediately.`)) return;
    setRevokeError(null);
    try { await revokeKey(id); reload(); } catch (e) { setRevokeError(e); }
  }

  return (
    <div className="space-y-3">
      <div>
        <h1 className="text-lg font-semibold">API keys</h1>
        <p className="text-slate-600">Keys let machines (the on-site collector, scripts) call the API for this company. Owners and admins only.</p>
      </div>
      <CreateForm onCreated={(key, name) => { setCreated({ key, name }); reload(); }} />
      {created && (
        <CopyOnce label={`New key: ${created.name}`} value={created.key}
          warning="Copy this key now. It is shown only once and cannot be recovered; if you lose it, revoke it and create a new one."
          onDone={() => setCreated(null)} />
      )}
      {revokeError != null && <ErrorNotice error={revokeError} />}
      {error != null ? <ErrorNotice error={error} /> : !data ? <Loading /> : data.length === 0 ? <Empty>No API keys yet.</Empty> : (
        <table className="w-full border border-slate-300 bg-white text-left">
          <thead className="bg-slate-50 text-xs uppercase text-slate-500">
            <tr><th className="px-3 py-2">Name</th><th className="px-3 py-2">Prefix</th><th className="px-3 py-2">Scopes</th><th className="px-3 py-2">Last used</th><th className="px-3 py-2">Status</th><th className="px-3 py-2" /></tr>
          </thead>
          <tbody className="divide-y divide-slate-200">
            {sortKeys(data).map((k) => (
              <tr key={k.id} className={isRevoked(k) ? "text-slate-400" : ""}>
                <td className="px-3 py-2">{k.name}</td>
                <td className="px-3 py-2 font-mono">{k.prefix}…</td>
                <td className="px-3 py-2 font-mono text-xs">{k.scopes.join(", ")}</td>
                <td className="px-3 py-2" title={k.last_used_at ?? ""}>{lastUsedLabel(k)}</td>
                <td className="px-3 py-2">{isRevoked(k) ? `Revoked ${k.revoked_at!.slice(0, 10)}` : "Active"}</td>
                <td className="px-3 py-2 text-right">
                  {!isRevoked(k) && <button type="button" onClick={() => revoke(k.id, k.name)} className="border border-red-400 px-2 py-0.5 text-red-800">Revoke</button>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
