"use client";
/** The same filters as the ticket list, on the project's items (brief 201). */
import { Button, Input, Select } from "@/components/ui/primitives";
import { PRIORITIES } from "@/features/tickets/types";
import { PRIORITY_LABEL } from "@/features/tickets/logic";
import { filterCount, kindLabel } from "./board-logic";
import { NO_FILTERS, type BoardConfig, type ItemFilters, type Row } from "./board-types";

const uniq = (xs: (string | null)[]) => [...new Set(xs.filter((x): x is string => !!x))].sort((a, b) => a.localeCompare(b));

export function FilterBar({ rows, board, filters, onChange }: { rows: Row[]; board: Pick<BoardConfig, "statuses">; filters: ItemFilters; onChange: (f: ItemFilters) => void }) {
  const set = (p: Partial<ItemFilters>) => onChange({ ...filters, ...p });
  const sel = (label: string, key: keyof ItemFilters, options: [string, string][]) => (
    <Select aria-label={label} value={String(filters[key])} className="h-9 w-auto min-w-0 px-2 text-sm" onChange={(e) => set({ [key]: e.target.value })}>
      <option value="">{label.replace("Filter by ", "All ").replace("Filter ", "All ")}</option>
      {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
    </Select>
  );
  const n = filterCount(filters);
  return (
    <div role="search" aria-label="Filter items" className="flex flex-wrap items-center gap-2">
      <Input aria-label="Search items" type="search" placeholder="Search or #1042" value={filters.q} className="h-9 w-44 px-2 text-sm" onChange={(e) => set({ q: e.target.value })} />
      {sel("Filter by status", "status", board.statuses.map((s) => [s.key, s.label]))}
      {sel("Filter by owner", "owner", uniq(rows.map((r) => r.owner)).map((o) => [o, o]))}
      {sel("Filter by team", "team", uniq(rows.map((r) => r.team)).map((o) => [o, o]))}
      {sel("Filter by kind", "kind", uniq(rows.map((r) => r.kind)).map((o) => [o, kindLabel(o)]))}
      {sel("Filter by priority", "priority", PRIORITIES.map((p) => [p, PRIORITY_LABEL[p]]))}
      {sel("Filter by machine", "machine", uniq(rows.map((r) => r.machine_id)).map((id) => [id, rows.find((r) => r.machine_id === id)?.machine_name ?? id]))}
      <label className="flex min-h-9 items-center gap-1.5 text-sm text-ink"><input type="checkbox" className="h-4 w-4 accent-[var(--color-accent)]" checked={filters.mine} onChange={(e) => set({ mine: e.target.checked })} />Mine</label>
      <label className="flex min-h-9 items-center gap-1.5 text-sm text-ink"><input type="checkbox" className="h-4 w-4 accent-[var(--color-accent)]" checked={filters.overdue} onChange={(e) => set({ overdue: e.target.checked })} />Overdue</label>
      {n > 0 && <Button size="sm" onClick={() => onChange(NO_FILTERS)}>Clear {n} filter{n === 1 ? "" : "s"}</Button>}
    </div>
  );
}
