"use client";
/** One row per person; a row with reports opens to show them. Name order, never by score. */
import Link from "next/link";
import { Fragment, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Table, Td, Th } from "@/components/ui/primitives";
import { getTeam } from "./api";
import { departmentHref, Goals, Kpis, personHref } from "./bits";
import { dateText } from "./logic";
import type { PersonRow } from "./types";

const COLS = 7;

export function PeopleTable({ rows, expandable = true }: { rows: PersonRow[]; expandable?: boolean }) {
  return (
    <Table aria-label="People">
      <thead><tr><Th>Person</Th><Th>Goals</Th><Th>Key KPIs</Th><Th>Projects at risk</Th><Th>Overdue tickets</Th><Th>Last check-in</Th><Th>Department</Th></tr></thead>
      <tbody>{rows.map((r) => <Person key={r.user_id} row={r} depth={0} expandable={expandable} />)}</tbody>
    </Table>
  );
}

function Person({ row, depth, expandable }: { row: PersonRow; depth: number; expandable: boolean }) {
  const [reports, setReports] = useState<PersonRow[] | null>(null);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<unknown>(null);
  async function toggle() {
    setOpen(!open);
    if (reports) return;
    try { setError(null); setReports((await getTeam({ scope: "direct", manager_id: row.user_id })).rows); } catch (e) { setError(e); }
  }
  return (
    <Fragment>
      <tr data-testid="person-row">
        <Td className="min-w-56">
          <div className="flex items-center gap-2" style={{ paddingLeft: `${depth * 1.25}rem` }}>
            {expandable && row.reports > 0
              ? <Button size="sm" variant="ghost" className="w-8" aria-expanded={open} aria-label={`Show reports of ${row.name}`} onClick={toggle}>{open ? "−" : "+"}</Button>
              : <span className="w-8" />}
            <div>
              <Link href={personHref(row.user_id)} className="font-medium text-ink underline">{row.name}</Link>
              <p className="text-xs text-ink-muted">{[row.title, row.reports ? `${row.reports} report${row.reports === 1 ? "" : "s"}` : null].filter(Boolean).join(" · ")}</p>
            </div>
          </div>
        </Td>
        <Td><Goals counts={row.goals} /></Td>
        <Td><Kpis kpis={row.kpis} /></Td>
        <Td className={row.projects_at_risk ? "font-semibold text-danger tabular-nums" : "tabular-nums"}>{row.projects_at_risk}</Td>
        <Td className={row.overdue_tickets ? "font-semibold text-danger tabular-nums" : "tabular-nums"}>{row.overdue_tickets}</Td>
        <Td className="whitespace-nowrap">{dateText(row.last_checkin)}</Td>
        <Td>{row.department_id ? <Link className="underline" href={departmentHref(row.department_id)}>{row.department}</Link> : "None"}</Td>
      </tr>
      {open && error != null && <tr><td colSpan={COLS}><ErrorNotice error={error} /></td></tr>}
      {open && reports?.map((r) => <Person key={r.user_id} row={r} depth={depth + 1} expandable />)}
    </Fragment>
  );
}
