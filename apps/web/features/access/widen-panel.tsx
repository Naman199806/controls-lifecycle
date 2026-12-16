"use client";
/** Settings › Page access (brief 230): the fixed table, and the pages an admin has opened wider. Widen only. */
import { useEffect, useState } from "react";
import { Button, Card, CardHeader, Field, PageHeader, Select } from "@/components/ui/primitives";
import { ErrorNotice } from "@/components/ui/error-notice";
import { addGrant, getMatrix, removeGrant, type Grant, type Matrix } from "./api";
import { DEPARTMENTS, LEVELS, pageRow, ROWS } from "./logic";

const words = (s: string) => s.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
const WIDENABLE = ROWS.filter((r) => r.widen && Object.values(r.cells).some((c) => Object.values(c).some((a) => a !== "open")));

export function WidenPanel() {
  const [data, setData] = useState<Matrix | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [page, setPage] = useState(WIDENABLE[0]?.key ?? "");
  const [department, setDepartment] = useState(DEPARTMENTS[0]);
  const [level, setLevel] = useState("");
  const [access, setAccess] = useState<Grant["access"]>("read-only");

  useEffect(() => { getMatrix().then(setData, setError); }, []);
  const run = (p: Promise<Matrix>) => { setError(null); p.then(setData, setError); };
  const row = pageRow(page);

  return (
    <div className="space-y-4">
      <PageHeader title="Page access" description="Who opens which page is a fixed table by department and level. An admin can open a page wider, never narrower. Every change is in the audit log." />
      {error ? <ErrorNotice error={error} /> : null}
      {data?.may_edit && (
        <Card className="space-y-3 p-4">
          <CardHeader title="Open a page wider" subtitle={row?.why} />
          <form className="flex flex-wrap items-end gap-3"
            onSubmit={(e) => { e.preventDefault(); run(addGrant({ page_key: page, department, level: level || null, access })); }}>
            <Field label="Page"><Select aria-label="Page" value={page} onChange={(e) => setPage(e.target.value)}>{WIDENABLE.map((r) => <option key={r.key} value={r.key}>{r.label}</option>)}</Select></Field>
            <Field label="Department"><Select aria-label="Department" value={department} onChange={(e) => setDepartment(e.target.value)}>{DEPARTMENTS.map((d) => <option key={d} value={d}>{words(d)}</option>)}</Select></Field>
            <Field label="Level"><Select aria-label="Level" value={level} onChange={(e) => setLevel(e.target.value)}><option value="">All levels</option>{LEVELS.map((x) => <option key={x} value={x}>{words(x)}</option>)}</Select></Field>
            <Field label="Access"><Select aria-label="Access" value={access} onChange={(e) => setAccess(e.target.value as Grant["access"])}><option value="read-only">Read only</option><option value="open">Open</option></Select></Field>
            <Button type="submit" variant="primary">Widen</Button>
          </form>
        </Card>
      )}
      <Card className="p-4">
        <CardHeader title="Widened here" />
        {data && data.grants.length === 0 && <p>Nothing: every role has the fixed access.</p>}
        <ul className="space-y-2">
          {data?.grants.map((g) => (
            <li key={`${g.page_key}:${g.department}:${g.level}`} className="flex flex-wrap items-center gap-3">
              <span>{pageRow(g.page_key)?.label ?? g.page_key}: {words(g.department)}, {g.level ? words(g.level) : "all levels"} · {g.access === "open" ? "Open" : "Read only"}</span>
              {data.may_edit && <Button size="sm" onClick={() => run(removeGrant(g))} aria-label={`Remove widening of ${pageRow(g.page_key)?.label ?? g.page_key} for ${words(g.department)}`}>Remove</Button>}
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}
