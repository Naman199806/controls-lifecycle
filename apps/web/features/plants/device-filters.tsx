"use client";
import { Field, Input, Select, type LifecycleStatus } from "@/components/ui/primitives";
import type { RowFilter } from "./device-rows";

const STATUS_OPTIONS: [LifecycleStatus, string][] = [
  ["discontinued", "Discontinued"], ["end_of_life", "End of Life"], ["active_mature", "Active Mature"], ["active", "Active"], ["unknown", "Unknown"],
];

export function DeviceFilters({ value, onChange, vendors, shown, total }: {
  value: RowFilter; onChange: (f: RowFilter) => void; vendors: string[]; shown: number; total: number;
}) {
  return (
    <div className="flex flex-wrap items-end gap-3">
      <div className="w-full sm:w-64">
        <Field label="Search catalog number">
          <Input className="h-10 font-mono" type="search" value={value.q} placeholder="1756-L61" onChange={(e) => onChange({ ...value, q: e.target.value })} />
        </Field>
      </div>
      <div className="w-[calc(50%-0.375rem)] sm:w-40">
        <Field label="Status">
          <Select className="h-10" value={value.status} onChange={(e) => onChange({ ...value, status: e.target.value as RowFilter["status"] })}>
            <option value="">All statuses</option>
            {STATUS_OPTIONS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </Select>
        </Field>
      </div>
      <div className="w-[calc(50%-0.375rem)] sm:w-52">
        <Field label="Vendor">
          <Select className="h-10" value={value.vendor} onChange={(e) => onChange({ ...value, vendor: e.target.value })}>
            <option value="">All vendors</option>
            {vendors.map((v) => <option key={v} value={v}>{v}</option>)}
          </Select>
        </Field>
      </div>
      <label className="flex h-10 items-center gap-2 text-sm text-ink">
        <input type="checkbox" className="size-4 accent-accent" checked={value.noSpareOnly} onChange={(e) => onChange({ ...value, noSpareOnly: e.target.checked })} />
        No spare only
      </label>
      <span className="ml-auto h-10 content-center text-xs tabular-nums text-ink-muted">{shown} of {total} devices</span>
    </div>
  );
}
