"use client";
/** Admin › Ops status (brief 291), Racklore staff only. Every site's collector health and data freshness, the 7-day SLOs
 *  with the error budget left, and the alerts firing now. Fixed rules decide each alert (services/api/src/api/core/telemetry_rules.py);
 *  the first checks for each one are in docs/runbooks/on-call.md. Read-only toward the plant. */
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, PageHeader, Stat, Table, Td, Th } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import Link from "next/link";
import { useState } from "react";
import { getOpsStatus } from "./api";
import { ALERT_LABEL, OVERALL_LABEL, SITE_LABEL, SITE_TONE, age, budgetLeft, budgetTone, clockLabel, p95Label, percent } from "./logic";
import { PC_CLOCK_LIMIT_S, pcClock } from "../source-clock/logic";
import { useT } from "@/lib/i18n/use-locale";
import type { OpsAlert, OpsSite, OpsStatus } from "./types";

function Alerts({ alerts }: { alerts: OpsAlert[] }) {
  if (!alerts.length) return <p role="status" className="px-4 py-3 text-sm text-ink-muted">No alerts firing.</p>;
  return (
    <ul className="divide-y divide-line" aria-label="Alerts firing">
      {alerts.map((a) => (
        <li key={a.key} className="flex flex-wrap items-start gap-2 px-4 py-2.5 text-sm">
          <Badge tone={a.severity === "page" ? "danger" : "info"}>{a.severity === "page" ? "Page" : "Warn"}</Badge>
          <span className="font-medium">{ALERT_LABEL[a.kind] ?? a.kind}</span>
          <span className="text-ink-muted">{a.message}</span>
        </li>
      ))}
    </ul>
  );
}

function Sites({ rows, now }: { rows: OpsSite[]; now: number }) {
  const { t } = useT();
  if (!rows.length) return <EmptyState title="No collector has reported yet" body="Each collector sends a heartbeat every minute once it is running. Install steps: docs/runbooks/collector-install.md." />;
  return (
    <Table caption="Collector health by site">
      <thead><tr><Th>Plant · site</Th><Th>Status</Th><Th>Last heartbeat</Th><Th>Newest tag value</Th><Th>Buffer</Th><Th>Clock</Th><Th>Version</Th></tr></thead>
      <tbody>
        {rows.map((s) => {
          const beat = (now - Date.parse(s.last_heartbeat)) / 1000;
          return (
            <tr key={`${s.tenant_id}/${s.site}`}>
              <Td className="font-medium">{s.tenant} · {s.site}
                <div className="text-xs font-normal"><Link className="text-accent-strong underline" href={`/trust/status/${s.tenant_id}`}>Public status page</Link></div></Td>
              <Td><Badge tone={SITE_TONE[s.status]}>{SITE_LABEL[s.status]}</Badge></Td>
              <Td>{age(Math.max(0, beat))} ago</Td>
              <Td>{s.data_age_s === null ? "no data yet" : `${age(s.data_age_s)} old`}</Td>
              <Td className="tabular-nums">{percent(s.buffer_fraction)}<div className="text-xs text-ink-muted">{s.buffer_depth.toLocaleString("en-US")} of {s.buffer_capacity.toLocaleString("en-US")}</div></Td>
              <Td className="tabular-nums">{clockLabel(s.clock_offset_s)}
                {s.clock_offset_s !== null && Math.abs(s.clock_offset_s) > PC_CLOCK_LIMIT_S && <div className="max-w-60 text-xs text-ink-muted">{pcClock(s.clock_offset_s, t)}</div>}</Td>
              <Td className="font-mono text-xs">{s.version}</Td>
            </tr>
          );
        })}
      </tbody>
    </Table>
  );
}

function Body({ d }: { d: OpsStatus }) {
  const s = d.slo;
  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Overall" value={OVERALL_LABEL[d.status]} tone={d.status === "bad" ? "danger" : undefined} hint={`${d.alerts.length} alert${d.alerts.length === 1 ? "" : "s"} firing`} />
        <Stat label="API availability, 7 days" value={percent(s.availability, 2)} tone={budgetTone(s.availability_budget_left)} hint={`Target ${percent(s.availability_target, 1)} · error budget ${budgetLeft(s.availability_budget_left)}`} />
        <Stat label="p95 latency, 7 days" value={p95Label(s.p95_seconds, s.p95_over_range)} tone={budgetTone(s.latency_budget_left)} hint={`Target under ${Math.round(s.p95_target_seconds * 1000)} ms · budget ${budgetLeft(s.latency_budget_left)}`} />
        <Stat label="Requests, 7 days" value={s.requests.toLocaleString("en-US")} hint="Sample data on the offline demo" />
      </div>
      <Card><CardHeader title="Alerts" subtitle={`Sent to: ${d.sinks.join(", ")}. What each one means and the first 3 checks: docs/runbooks/on-call.md`} /><Alerts alerts={d.alerts} /></Card>
      <section aria-labelledby="sites-h"><h2 id="sites-h" className="mb-2 text-sm font-semibold text-ink">Sites</h2><Sites rows={d.sites} now={Date.parse(d.generated_at)} /></section>
      <section aria-labelledby="routes-h">
        <h2 id="routes-h" className="mb-2 text-sm font-semibold text-ink">Routes with errors</h2>
        {d.route_errors.length === 0 ? <p className="text-sm text-ink-muted">No failed requests since the API started.</p> : (
          <Table caption="Errors per route">
            <thead><tr><Th>Route</Th><Th>Requests</Th><Th>Server errors (5xx)</Th><Th>Client errors (4xx)</Th></tr></thead>
            <tbody>{d.route_errors.map((r) => (
              <tr key={r.route}><Td className="font-mono text-xs">{r.route}</Td><Td className="tabular-nums">{r.requests.toLocaleString("en-US")}</Td>
                <Td className="tabular-nums">{r.server_errors}</Td><Td className="tabular-nums">{r.client_errors}</Td></tr>
            ))}</tbody>
          </Table>
        )}
      </section>
    </div>
  );
}

export function OpsView() {
  const { data, error, reload } = useLoad(getOpsStatus, []);
  const [checked, setChecked] = useState(false);
  return (
    <div>
      <PageHeader title="Ops status" description="Collector health, data freshness and error budget for every site, so we know before the plant calls."
        actions={<span className="flex items-center gap-2">{checked && <span role="status" className="text-xs text-ink-muted">Checked just now</span>}<Button size="sm" onClick={() => { setChecked(true); reload(); }}>Refresh</Button></span>} />
      {error ? <ErrorNotice error={error} /> : data ? <Body d={data} /> : <SkeletonRows rows={4} />}
    </div>
  );
}
