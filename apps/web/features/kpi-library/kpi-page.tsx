"use client";
/** One KPI: definition, citation, data status per owner and the weekly trend of the picked owner. */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { MetricValue } from "@/components/metric/metric-value";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, PageHeader, Table, Td, Th, cx } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { kpiLibrary, KPI_USE_API } from "./api";
import { goodText, statusText } from "./logic";

export function KpiPage({ kpiKey }: { kpiKey: string }) {
  const router = useRouter();
  const [owner, setOwner] = useState<string | undefined>(undefined);
  const [error, setError] = useState<unknown>(null);
  const ctx = useLoad(() => kpiLibrary.detail(kpiKey, owner), [kpiKey, owner]);
  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading the KPI" />;
  const { kpi, owners, trend, selected_owner_id } = ctx.data;
  const max = Math.max(...trend.map((t) => Math.abs(t.value ?? 0)), 0);
  async function remove() {
    try { await kpiLibrary.remove(kpi.key); router.push(`/settings/kpis?dept=${kpi.department_key}`); } catch (e) { setError(e); }
  }
  const facts: [string, React.ReactNode][] = [
    ["Formula", kpi.formula_text],
    ["Unit and direction", `${kpi.unit || "number"}, ${goodText(kpi.direction).toLowerCase()}`],
    ["Measured per", `${kpi.owner_kinds.join(", ")}; by day and by week`],
    ["Source", <span key="s" data-testid="citation">{kpi.source}</span>],
    ["Data needed", <span key="d">{kpi.data_needed}. {kpi.module_href ? <Link className="underline" href={kpi.module_href}>{kpi.module_name}</Link> : kpi.module_name}</span>],
  ];
  return (
    <div data-testid="kpi-page">
      <Breadcrumbs items={[{ label: "KPI library", href: `/settings/kpis?dept=${kpi.department_key}` }, { label: kpi.name }]} />
      <PageHeader title={kpi.name} description={kpi.definition ?? kpi.formula_text}
        actions={<>
          {!KPI_USE_API && <Badge tone="info">Sample data</Badge>}
          {kpi.custom && <><Badge tone="info">Custom</Badge><Button variant="danger" onClick={remove}>Delete</Button></>}
        </>} />
      {error != null && <div className="mb-3"><ErrorNotice error={error} /></div>}
      <Card className="mb-4">
        <dl className="grid gap-x-4 gap-y-2 p-4 text-sm sm:grid-cols-[10rem_1fr]">
          {facts.map(([label, body]) => (<div key={label} className="contents"><dt className="text-ink-muted">{label}</dt><dd className="text-ink">{body}</dd></div>))}
        </dl>
      </Card>
      <Card className="mb-4">
        <CardHeader title="Owners" subtitle="Data status of each, for the newest week with data." />
        {owners.length === 0 ? <div className="p-4"><EmptyState title="No data yet" body={kpi.feed_hint} /></div> : (
          <div className="overflow-x-auto">
            <Table>
              <thead><tr><Th>Owner</Th><Th>Value</Th><Th>Data</Th><Th>Inputs, or what would feed it</Th></tr></thead>
              <tbody>{owners.map((o) => (
                <tr key={o.owner_id} data-testid="owner-row" className={cx(o.owner_id === selected_owner_id && "bg-surface-sunken")}>
                  <Td><button type="button" className="min-h-8 text-left font-medium underline-offset-2 hover:underline" aria-pressed={o.owner_id === selected_owner_id} onClick={() => setOwner(o.owner_id)}>{o.owner_name}</button></Td>
                  <Td><MetricValue kpi={kpi.key} unit={kpi.unit} value={o.value} owner={{ id: o.owner_id, name: o.owner_name }} period={o.period_start} status={o.status} coverage={o.coverage_pct} hint={o.feed_hint} /></Td>
                  <Td>{statusText(o.status, o.coverage_pct)}</Td>
                  <Td>{o.status === "live" ? o.inputs : [o.inputs, o.feed_hint].filter(Boolean).join(". ")}</Td>
                </tr>
              ))}</tbody>
            </Table>
          </div>
        )}
      </Card>
      {trend.length > 0 && (
        <Card>
          <CardHeader title="Trend by week" />
          <ul className="space-y-1.5 p-4" data-testid="trend">
            {trend.map((t) => (
              <li key={t.period_start} className="grid grid-cols-[6.5rem_1fr_7rem] items-center gap-2 text-sm">
                <span className="text-ink-muted">{t.period_start}</span>
                <span className="h-2 rounded bg-surface-sunken" aria-hidden="true">
                  {t.value !== null && max > 0 && <span className="block h-2 rounded bg-accent" style={{ width: `${(Math.abs(t.value) / max) * 100}%` }} />}
                </span>
                <MetricValue kpi={kpi.key} unit={kpi.unit} value={t.value} owner={{ id: t.owner_id, name: t.owner_name }} period={t.period_start} status={t.status} coverage={t.coverage_pct} className="text-right text-ink" />
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}
