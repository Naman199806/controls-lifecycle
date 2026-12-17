"use client";
/** Settings > KPI library: browse by department (`?dept=`), with the data status of each KPI. */
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, PageHeader, Table, Td, Th, cx } from "@/components/ui/primitives";
import { PageSkeleton } from "@/components/ui/skeleton";
import { NextStep } from "@/features/empty-states";
import { useLoad } from "@/features/plants/use-load";
import { kpiLibrary, KPI_USE_API } from "./api";
import { CustomForm } from "./custom-form";
import { countsText, goodText } from "./logic";

export function LibraryPage() {
  const wanted = useSearchParams().get("dept");
  const ctx = useLoad(() => kpiLibrary.library(), []);
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <PageSkeleton shape="table" label="Loading the KPI library" heading />;
  const lib = ctx.data;
  const dept = lib.departments.find((d) => d.key === wanted) ?? lib.departments[1];
  const kpis = lib.kpis.filter((k) => k.department_key === dept.key);
  async function recompute() {
    setBusy(true); setError(null);
    try { await kpiLibrary.refresh(); ctx.reload(); } catch (e) { setError(e); } finally { setBusy(false); }
  }
  return (
    <div data-testid="kpi-library">
      <PageHeader title="KPI library" description="Fixed formulas with their source. Where the data does not exist yet, the KPI says so."
        actions={<>
          {!KPI_USE_API && <Badge tone="info">Sample data</Badge>}
          {lib.can_admin && KPI_USE_API && <Button disabled={busy} onClick={recompute}>{busy ? "Computing…" : "Recompute now"}</Button>}
          {lib.can_admin && <Button variant="primary" onClick={() => setAdding(true)}>New custom KPI</Button>}
        </>} />
      {error != null && <div className="mb-3"><ErrorNotice error={error} /></div>}
      {adding && <CustomForm library={lib} onCancel={() => setAdding(false)} onSaved={() => { setAdding(false); ctx.reload(); }} />}
      <nav aria-label="Departments" className="mb-4 flex flex-wrap gap-1.5">
        {lib.departments.map((d) => (
          <Link key={d.key} href={`/settings/kpis?dept=${d.key}`} aria-current={d.key === dept.key ? "page" : undefined}
            className={cx("inline-flex min-h-9 items-center rounded-full border px-3 text-sm", d.key === dept.key ? "border-accent bg-surface font-semibold text-ink" : "border-line text-ink-muted hover:text-ink")}>
            {d.name}
          </Link>
        ))}
      </nav>
      {!lib.computed_at && (
        <div className="mb-4">
          <NextStep step="tagStops" title="No KPI has been computed yet" why="Stop reasons are what many KPIs here are counted from, so losses have a cause you can act on." />
        </div>
      )}
      <Card>
        <div className="overflow-x-auto">
          <Table>
            <thead><tr><Th>KPI</Th><Th>Formula</Th><Th>Good</Th><Th>Data</Th></tr></thead>
            <tbody>{kpis.map((k) => (
              <tr key={k.key} data-testid="kpi-row" data-key={k.key}>
                <Td>
                  <Link className="font-medium text-ink underline-offset-2 hover:underline" href={`/settings/kpis/${encodeURIComponent(k.key)}`}>{k.name}</Link>
                  {k.custom && <span className="ml-2"><Badge tone="info">Custom</Badge></span>}
                </Td>
                <Td>{k.formula_text}{k.unit && k.unit !== "cost" ? ` (${k.unit})` : ""}</Td>
                <Td>{goodText(k.direction)}</Td>
                <Td>{countsText(k.counts)}</Td>
              </tr>
            ))}</tbody>
          </Table>
        </div>
      </Card>
      {lib.computed_at && <p className="mt-2 text-xs text-ink-faint">Values computed {new Date(lib.computed_at).toLocaleString()}.</p>}
    </div>
  );
}
