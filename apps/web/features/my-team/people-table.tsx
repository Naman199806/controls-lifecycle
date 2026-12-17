"use client";
/** One row per person; a row with reports opens to show them. Name order, never by score. On the shared table (brief 250). */
import Link from "next/link";
import { useMemo, useState } from "react";
import { DataTable, type Column } from "@/components/ui/data-table";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button } from "@/components/ui/primitives";
import { getTeam } from "./api";
import { departmentHref, Goals, Kpis, personHref } from "./bits";
import { dateText } from "./logic";
import type { PersonRow } from "./types";

export function PeopleTable({ rows, expandable = true, depth = 0 }: { rows: PersonRow[]; expandable?: boolean; depth?: number }) {
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [reports, setReports] = useState<Record<string, PersonRow[] | { error: unknown }>>({});
  async function toggle(row: PersonRow) {
    const was = open.has(row.user_id);
    setOpen((s) => { const n = new Set(s); if (was) n.delete(row.user_id); else n.add(row.user_id); return n; });
    if (was || reports[row.user_id] && !("error" in (reports[row.user_id] as object))) return;
    try { setReports((r) => ({ ...r, [row.user_id]: [] })); const got = (await getTeam({ scope: "direct", manager_id: row.user_id })).rows; setReports((r) => ({ ...r, [row.user_id]: got })); }
    catch (error) { setReports((r) => ({ ...r, [row.user_id]: { error } })); }
  }
  const columns = useMemo<Column<PersonRow>[]>(() => [
    { id: "person", header: "Person", pinned: true, sortable: false, phone: 1, className: "min-w-56", value: (r) => r.name, searchText: (r) => r.title ?? "",
      cell: (r) => (
        <div className="flex items-center gap-2">
          {expandable && r.reports > 0
            ? <Button size="sm" variant="ghost" className="w-8" aria-expanded={open.has(r.user_id)} aria-label={`Show reports of ${r.name}`} onClick={() => void toggle(r)}>{open.has(r.user_id) ? "−" : "+"}</Button>
            : <span className="w-8" />}
          <div>
            <Link href={personHref(r.user_id)} className="font-medium text-ink underline">{r.name}</Link>
            <p className="text-xs text-ink-muted">{[r.title, r.reports ? `${r.reports} report${r.reports === 1 ? "" : "s"}` : null].filter(Boolean).join(" · ")}</p>
          </div>
        </div>
      ) },
    { id: "goals", header: "Goals", sortable: false, value: () => "", cell: (r) => <Goals counts={r.goals} />, noExport: true },
    { id: "kpis", header: "Key KPIs", sortable: false, value: () => "", cell: (r) => <Kpis kpis={r.kpis} />, noExport: true },
    { id: "risk", header: "Projects at risk", numeric: true, sortable: false, phone: 2, value: (r) => r.projects_at_risk, cell: (r) => <span className={r.projects_at_risk ? "font-semibold text-danger" : undefined}>{r.projects_at_risk}</span> },
    { id: "overdue", header: "Overdue tickets", numeric: true, sortable: false, phone: 3, value: (r) => r.overdue_tickets, cell: (r) => <span className={r.overdue_tickets ? "font-semibold text-danger" : undefined}>{r.overdue_tickets}</span> },
    { id: "checkin", header: "Last check-in", sortable: false, className: "whitespace-nowrap", value: (r) => dateText(r.last_checkin) },
    { id: "department", header: "Department", sortable: false, value: (r) => r.department ?? "None", cell: (r) => (r.department_id ? <Link className="underline" href={departmentHref(r.department_id)}>{r.department}</Link> : "None") },
    // eslint-disable-next-line react-hooks/exhaustive-deps
  ], [open, expandable]);
  return (
    <DataTable<PersonRow> tableId={depth ? "people-reports" : "people"} label={depth ? "Reports" : "People"} noun={{ one: "person", many: "people" }}
      chrome="table" columns={columns} rows={rows} rowId={(r) => r.user_id} rowTestId="person-row" maxHeightClass="max-h-none"
      expandedIds={open}
      renderExpanded={(r) => {
        const got = reports[r.user_id];
        if (!got) return null;
        if ("error" in got) return <ErrorNotice error={got.error} />;
        return got.length ? <PeopleTable rows={got} expandable depth={depth + 1} /> : null;
      }} />
  );
}
