"use client";
import { useTenant } from "./tenant-provider";

/** Header control: shown only when the user belongs to more than one company. Sits on the dark app shell. */
export function TenantSwitcher() {
  const { tenants, active, select } = useTenant();
  if (!tenants || tenants.length < 2 || !active) {
    return active ? <span className="truncate text-sidebar-ink" title="Your company">{active.name}</span> : null;
  }
  return (
    <label className="flex min-w-0 items-center gap-1">
      <span className="sr-only">Company</span>
      <select value={active.id} onChange={(e) => select(e.target.value)} aria-label="Switch company"
        className="h-8 max-w-full rounded-md border border-sidebar-active bg-sidebar-active px-2 text-sm text-sidebar-ink focus:border-accent focus:outline-none">
        {tenants.map((t) => <option key={t.id} value={t.id}>{t.name} ({t.role})</option>)}
      </select>
    </label>
  );
}
