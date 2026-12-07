"use client";
import { useTenant } from "@/features/tenants/tenant-provider";

/** Company picker for the sidebar. A select when the user has several companies, the name when one, nothing in API-key mode. */
export function TenantMenu() {
  const { tenants, active, select } = useTenant();
  if (!active) return null;
  const many = !!tenants && tenants.length > 1;
  return (
    <div className="px-3">
      <div className="mb-1 px-1 text-[11px] font-medium uppercase tracking-wide text-sidebar-ink/70">Company</div>
      {many ? (
        <label className="block">
          <span className="sr-only">Switch company</span>
          <select value={active.id} onChange={(e) => select(e.target.value)} aria-label="Switch company"
            className="h-10 w-full rounded-md border border-white/10 bg-sidebar-active px-2 text-sm text-white focus:border-accent focus:outline-none md:h-9">
            {tenants!.map((t) => <option key={t.id} value={t.id}>{t.name} ({t.role})</option>)}
          </select>
        </label>
      ) : (
        <div className="truncate rounded-md bg-sidebar-active px-2 py-2 text-sm text-white" title="Your company">{active.name}</div>
      )}
    </div>
  );
}
