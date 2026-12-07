"use client";
import { useTenant } from "./tenant-provider";

/** Header control: shown only when the user belongs to more than one company. */
export function TenantSwitcher() {
  const { tenants, active, select } = useTenant();
  if (!tenants || tenants.length < 2 || !active) {
    return active ? <span className="text-slate-300" title="Your company">{active.name}</span> : null;
  }
  return (
    <label className="flex items-center gap-1">
      <span className="sr-only">Company</span>
      <select value={active.id} onChange={(e) => select(e.target.value)} className="rounded border border-slate-500 bg-slate-700 px-1 py-0.5 text-slate-100" aria-label="Switch company">
        {tenants.map((t) => <option key={t.id} value={t.id}>{t.name} ({t.role})</option>)}
      </select>
    </label>
  );
}
